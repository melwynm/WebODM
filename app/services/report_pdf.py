"""
Branded PDF version of the project report: logo, maps, volumes and issues.

The numbers and texts come from build_project_progress_report (or from the
copy saved when a monitoring run was published); this module only adds the
pictures and the layout. The logo, organization and color are the ones of the
application settings (Administration > Brand and Theme).
"""
import logging
import os
import re
from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from django.utils import timezone
from PIL import Image, ImageOps
from reportlab.lib.colors import Color, HexColor, white
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, NextPageTemplate,
    PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from app import models
from app.services.monitoring import MonitoringError, monitoring_layer_path
from app.services.report_maps import ELEVATION_RAMP, THERMAL_RAMP, overlay_raster, task_map

logger = logging.getLogger('app.logger')

FONT, FONT_BOLD = 'Carlito', 'Carlito-Bold'
FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static', 'app', 'fonts', 'carlito')

PAGE_WIDTH, PAGE_HEIGHT = A4
MARGIN = 18 * mm
CONTENT_WIDTH = PAGE_WIDTH - 2 * MARGIN

INK = HexColor('#1c2530')
MUTED = HexColor('#5b6672')
LINE = HexColor('#d8dee4')
SOFT = HexColor('#f4f6f8')
DEFAULT_BRAND = '#0b63ce'
MEASUREMENT_COLOR = HexColor('#ffd400')
PRIORITY_COLORS = {
    'critical': HexColor('#8e1538'),
    'high': HexColor('#c8401a'),
    'medium': HexColor('#a86a00'),
    'low': HexColor('#3f6b8a'),
}
PRIORITY_ORDER = ('critical', 'high', 'medium', 'low')

# Report of a project with many surveys: show maps of the latest ones, list all of them
MAX_MEASUREMENT_MAPS = 4
MAX_FIELD_PHOTOS = 12
MAX_TEXT = 1500

BASE_METHODS = {
    'triangulate': 'Surface between the edge points',
    'plane': 'Plane through the edge points',
    'average': 'Average height of the edge',
    'highest': 'Highest point of the edge',
    'lowest': 'Lowest point of the edge',
    'custom': 'Chosen height',
}


def _register_fonts():
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, os.path.join(FONT_DIR, 'Carlito-Regular.ttf')))
        pdfmetrics.registerFont(TTFont(FONT_BOLD, os.path.join(FONT_DIR, 'Carlito-Bold.ttf')))
        pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD, italic=FONT, boldItalic=FONT_BOLD)


def _text(value, limit=MAX_TEXT):
    """Text written by people, safe to use in a paragraph"""
    value = re.sub(r'[^\x20-\uFFFF\n]|[\uFFFE\uFFFF]', ' ', str(value or '').replace('\r\n', '\n')).strip()
    if len(value) > limit:
        value = value[:limit].rstrip() + '…'
    return escape(value).replace('\n', '<br/>')


def _number(value, decimals=0):
    return '{:,.{}f}'.format(value, decimals)


def _quantity(value, unit, small_decimals=1):
    """1,234 m³ but 12.3 m³: decimals only where they mean something"""
    if value is None:
        return '–'
    return '{} {}'.format(_number(value, 0 if abs(value) >= 1000 else small_decimals), unit)


def _area(value):
    if value is None:
        return '–'
    return '{} ha'.format(_number(value / 10000, 2)) if value >= 10000 else _quantity(value, 'm²')


def _date(value):
    if not value:
        return ''
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        return ''
    if parsed.tzinfo is not None:
        parsed = timezone.localtime(parsed)
    return '{} {}'.format(parsed.day, parsed.strftime('%B %Y'))


def _luminance(color):
    def linear(channel):
        return channel / 12.92 if channel <= 0.03928 else ((channel + 0.055) / 1.055) ** 2.4
    return 0.2126 * linear(color.red) + 0.7152 * linear(color.green) + 0.0722 * linear(color.blue)


class Brand:
    def __init__(self):
        setting = models.Setting.objects.select_related('theme').first()
        self.name = (setting.organization_name or setting.app_name) if setting else 'WebODM'
        self.website = (setting.organization_website or '') if setting else ''
        self.color = self._color(setting.theme if setting else None)
        self.logo = self._logo(setting)
        self.logo_needs_plate = False
        if self.logo is not None:
            # A white logo cannot be seen on white paper
            small = self.logo.copy()
            small.thumbnail((64, 64))
            visible = [p for p in small.getdata() if p[3] > 128]
            self.logo_needs_plate = bool(visible) and sum(min(p[:3]) for p in visible) / len(visible) > 225

    @staticmethod
    def _color(theme):
        for field in ('header_background', 'button_primary', 'tertiary') if theme else ():
            try:
                color = HexColor(getattr(theme, field)[:7])
            except (TypeError, ValueError):
                continue
            # White text has to be readable on it
            if 1.05 / (_luminance(color) + 0.05) >= 4.5:
                return color
        return HexColor(DEFAULT_BRAND)

    @staticmethod
    def _logo(setting):
        if not setting or not setting.app_logo:
            return None
        try:
            with Image.open(setting.app_logo.path) as image:
                logo = image.convert('RGBA')
            logo.thumbnail((900, 900))
            box = logo.getchannel('A').getbbox()
            return logo.crop(box) if box else None
        except Exception as e:
            logger.warning("Cannot use the logo in the report: {}".format(e))
            return None

    def draw_logo(self, canvas, x, top, max_width, max_height):
        """Draws the logo from its top left corner and returns its width"""
        if self.logo is None:
            return 0
        pad = 2 * mm if self.logo_needs_plate else 0
        scale = min((max_width - 2 * pad) / self.logo.width, (max_height - 2 * pad) / self.logo.height)
        width, height = self.logo.width * scale, self.logo.height * scale
        if pad:
            canvas.setFillColor(self.color)
            canvas.roundRect(x, top - height - 2 * pad, width + 2 * pad, height + 2 * pad, 1.5 * mm, stroke=0, fill=1)
        canvas.drawImage(ImageReader(self.logo), x + pad, top - pad - height, width, height, mask='auto')
        return width + 2 * pad


def _jpeg(image, quality=84):
    buffer = BytesIO()
    image.convert('RGB').save(buffer, 'JPEG', quality=quality)
    buffer.seek(0)
    return ImageReader(buffer)


def _positions(geometry):
    """All the points of a GeoJSON geometry, one list for each line or ring"""
    kind, coordinates = (geometry or {}).get('type'), (geometry or {}).get('coordinates')
    if not coordinates:
        return []
    if kind == 'Point':
        return [[coordinates]]
    if kind in ('LineString', 'MultiPoint'):
        return [coordinates]
    if kind in ('Polygon', 'MultiLineString'):
        return coordinates
    if kind == 'MultiPolygon':
        return [ring for polygon in coordinates for ring in polygon]
    return []


class Mark:
    """A measurement or an issue placed on a map"""

    def __init__(self, label, geometry, color, text_color=white):
        self.label = label
        self.closed = (geometry or {}).get('type') in ('Polygon', 'MultiPolygon')
        self.is_line = self.closed or (geometry or {}).get('type') in ('LineString', 'MultiLineString')
        self.parts = _positions(geometry)
        self.color = color
        self.text_color = text_color

    def place(self, report_map):
        """Lines in the picture and place of the label, None when it is outside of the map"""
        try:
            parts = [report_map.fractions(part) for part in self.parts if part]
        except Exception:
            return None
        points = [p for part in parts for p in part]
        if not points:
            return None
        outline = parts[0][:-1] if self.closed and len(parts[0]) > 3 else points
        x = sum(p[0] for p in outline) / len(outline)
        y = sum(p[1] for p in outline) / len(outline)
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        return parts, (x, y)


class MapFigure(Flowable):
    """Map with its marks, scale bar, north arrow and legend"""

    def __init__(self, report_map, marks=(), max_height=150 * mm, legend=None, width=CONTENT_WIDTH):
        super().__init__()
        self.map = report_map
        self.legend = legend
        scale = min(width / report_map.width, max_height / report_map.height)
        self.map_width, self.map_height = report_map.width * scale, report_map.height * scale
        self.width = width
        self.height = self.map_height + (9 * mm if legend else 0)
        self.placed = []
        for mark in marks:
            place = mark.place(report_map)
            if place:
                self.placed.append((mark, place))

    def wrap(self, available_width, available_height):
        return self.width, self.height

    def draw(self):
        canvas = self.canv
        bottom = self.height - self.map_height
        left = (self.width - self.map_width) / 2

        canvas.saveState()
        clip = canvas.beginPath()
        clip.rect(left, bottom, self.map_width, self.map_height)
        canvas.clipPath(clip, stroke=0, fill=0)
        canvas.drawImage(_jpeg(self.map.image), left, bottom, self.map_width, self.map_height)

        def point(fraction):
            return left + fraction[0] * self.map_width, bottom + (1 - fraction[1]) * self.map_height

        for mark, (parts, _) in self.placed:
            if not mark.is_line:
                continue
            path = canvas.beginPath()
            for part in parts:
                path.moveTo(*point(part[0]))
                for fraction in part[1:]:
                    path.lineTo(*point(fraction))
                if mark.closed:
                    path.close()
            # Dark line under the colored one, to be seen on any ground
            canvas.setLineJoin(1)
            canvas.setStrokeColor(INK)
            canvas.setLineWidth(2.6)
            canvas.drawPath(path, stroke=1, fill=0)
            canvas.setStrokeColor(mark.color)
            canvas.setFillColor(Color(mark.color.red, mark.color.green, mark.color.blue, alpha=0.1))
            canvas.setLineWidth(1.4)
            canvas.drawPath(path, stroke=1, fill=1 if mark.closed else 0)

        for mark, (_, label) in self.placed:
            x, y = point(label)
            size = 7.5
            radius = max(size * 0.85, pdfmetrics.stringWidth(mark.label, FONT_BOLD, size) / 2 + 2.2)
            canvas.setFillColor(mark.color)
            canvas.setStrokeColor(white if mark.text_color == white else INK)
            canvas.setLineWidth(0.9)
            canvas.circle(x, y, radius, stroke=1, fill=1)
            canvas.setFillColor(mark.text_color)
            canvas.setFont(FONT_BOLD, size)
            canvas.drawCentredString(x, y - size * 0.32, mark.label)

        self._draw_scale(canvas, left, bottom)
        self._draw_north(canvas, left + self.map_width, bottom + self.map_height)
        canvas.restoreState()

        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.6)
        canvas.rect(left, bottom, self.map_width, self.map_height, stroke=1, fill=0)
        if self.legend:
            self._draw_legend(canvas, left)

    def _draw_scale(self, canvas, left, bottom):
        meters = self.map.width_meters()
        if not meters:
            return
        longest = meters * 0.28
        length = max((step * 10 ** power for power in range(-2, 6) for step in (1, 2, 5)
                      if step * 10 ** power <= longest), default=None)
        if not length:
            return
        width = length / meters * self.map_width
        label = '{:g} km'.format(length / 1000) if length >= 1000 else '{:g} m'.format(length)
        box = max(width, pdfmetrics.stringWidth(label, FONT_BOLD, 7.5)) + 4 * mm
        x, y = left + 3 * mm, bottom + 3 * mm
        canvas.setFillColor(Color(1, 1, 1, alpha=0.88))
        canvas.roundRect(x, y, box, 7 * mm, 1 * mm, stroke=0, fill=1)
        canvas.setFillColor(INK)
        canvas.setFont(FONT_BOLD, 7.5)
        canvas.drawString(x + 2 * mm, y + 3.6 * mm, label)
        canvas.setStrokeColor(INK)
        canvas.setLineWidth(1.3)
        canvas.line(x + 2 * mm, y + 2 * mm, x + 2 * mm + width, y + 2 * mm)

    def _draw_north(self, canvas, right, top):
        x, y = right - 7 * mm, top - 7.5 * mm
        canvas.setFillColor(Color(1, 1, 1, alpha=0.88))
        canvas.circle(x, y, 4.6 * mm, stroke=0, fill=1)
        canvas.setFillColor(INK)
        arrow = canvas.beginPath()
        arrow.moveTo(x, y + 3.7 * mm)
        arrow.lineTo(x - 1.7 * mm, y - 0.6 * mm)
        arrow.lineTo(x, y + 0.3 * mm)
        arrow.lineTo(x + 1.7 * mm, y - 0.6 * mm)
        arrow.close()
        canvas.drawPath(arrow, stroke=0, fill=1)
        canvas.setFont(FONT_BOLD, 7)
        canvas.drawCentredString(x, y - 3.4 * mm, 'N')

    def _draw_legend(self, canvas, left):
        y = 2.2 * mm
        canvas.setFont(FONT, 8)
        if 'ramp' in self.legend:
            low, high = self.legend['labels']
            canvas.setFillColor(MUTED)
            canvas.drawString(left, y, low)
            x = left + pdfmetrics.stringWidth(low, FONT, 8) + 2 * mm
            width = 52 * mm
            canvas.saveState()
            path = canvas.beginPath()
            path.rect(x, y - 0.4 * mm, width, 3 * mm)
            canvas.clipPath(path, stroke=0, fill=0)
            canvas.linearGradient(x, y, x + width, y, [Color(*(c / 255 for c in rgb)) for rgb in self.legend['ramp']])
            canvas.restoreState()
            canvas.setFillColor(MUTED)
            canvas.drawString(x + width + 2 * mm, y, high)
        else:
            x = left
            for color, label in self.legend['colors']:
                canvas.setFillColor(color)
                canvas.rect(x, y - 0.3 * mm, 3 * mm, 3 * mm, stroke=0, fill=1)
                canvas.setFillColor(MUTED)
                canvas.drawString(x + 4.5 * mm, y, label)
                x += 4.5 * mm + pdfmetrics.stringWidth(label, FONT, 8) + 6 * mm


class PhotoCell(Flowable):
    def __init__(self, image, width, height):
        super().__init__()
        self.image, self.width, self.height = image, width, height

    def wrap(self, available_width, available_height):
        return self.width, self.height

    def draw(self):
        self.canv.drawImage(_jpeg(self.image, 80), 0, 0, self.width, self.height)


class NumberedCanvas(Canvas):
    """Page footers with the total number of pages, known only at the end"""
    brand = None
    footer = ''

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages = []

    def showPage(self):
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for page in self._pages:
            self.__dict__.update(page)
            if self._pageNumber > 1:
                self.setStrokeColor(LINE)
                self.setLineWidth(0.6)
                self.line(MARGIN, 13 * mm, PAGE_WIDTH - MARGIN, 13 * mm)
                self.setFont(FONT, 8)
                self.setFillColor(MUTED)
                self.drawString(MARGIN, 8.6 * mm, self.footer)
                self.drawRightString(PAGE_WIDTH - MARGIN, 8.6 * mm, 'Page {} of {}'.format(self._pageNumber, total))
            super().showPage()
        super().save()


def _fit(text, font, size, width):
    """One line of text, shortened when it does not fit"""
    if pdfmetrics.stringWidth(text, font, size) <= width:
        return text
    while text and pdfmetrics.stringWidth(text + '…', font, size) > width:
        text = text[:-1]
    return text.rstrip() + '…'


class ReportPdf:
    def __init__(self, project, report, client_name=''):
        _register_fonts()
        self.project = project
        self.report = report
        self.client_name = re.sub(r'\s+', ' ', client_name or '').strip()[:120]
        self.brand = Brand()
        self.tasks = {str(task.id): task for task in project.task_set.all()}
        self.maps = {}
        self._make_styles()

    def _make_styles(self):
        base = ParagraphStyle('body', fontName=FONT, fontSize=10, leading=14, textColor=INK, splitLongWords=1)
        def style(name, **kwargs):
            return ParagraphStyle(name, parent=base, **kwargs)
        self.body = base
        self.muted = style('muted', textColor=MUTED, fontSize=9, leading=12.5)
        self.heading = style('heading', fontName=FONT_BOLD, fontSize=17, leading=21, spaceAfter=3 * mm,
                             textColor=self.brand.color)
        self.subheading = style('subheading', fontName=FONT_BOLD, fontSize=11.5, leading=15, spaceBefore=4 * mm,
                                spaceAfter=2 * mm)
        self.bullet = style('bullet', leftIndent=4.5 * mm, bulletIndent=0.5 * mm, spaceAfter=1 * mm)
        self.cell = style('cell', fontSize=8.8, leading=11.4)
        self.cell_right = style('cell_right', fontSize=8.8, leading=11.4, alignment=TA_RIGHT)
        self.head = style('head', fontName=FONT_BOLD, fontSize=8.4, leading=10.6, textColor=white)
        self.head_right = style('head_right', fontName=FONT_BOLD, fontSize=8.4, leading=10.6,
                                textColor=white, alignment=TA_RIGHT)
        self.figure_value = style('figure_value', fontName=FONT_BOLD, fontSize=17, leading=20,
                                  textColor=self.brand.color)
        self.figure_label = style('figure_label', fontSize=8.8, leading=11, textColor=MUTED)

    def build(self):
        report = self.report
        title = report['report_template']['title']
        buffer = BytesIO()
        footer = _fit('{}  |  {}  |  {}'.format(self.brand.name, report['project']['name'], title), FONT, 8,
                      CONTENT_WIDTH - 30 * mm)
        canvas_class = type('ReportCanvas', (NumberedCanvas,), {'footer': footer})

        document = BaseDocTemplate(
            buffer, pagesize=A4, title='{} - {}'.format(report['project']['name'], title),
            author=self.brand.name, subject=title, creator='WebODM',
        )
        frame = Frame(MARGIN, 17 * mm, CONTENT_WIDTH, PAGE_HEIGHT - 17 * mm - 26 * mm,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        document.addPageTemplates([
            PageTemplate('cover', [frame], onPage=self._draw_cover),
            PageTemplate('page', [frame], onPage=self._draw_header),
        ])

        # The cover is drawn on the page itself
        story = [NextPageTemplate('page'), PageBreak()]
        for section in (self._summary, self._site_map, self._volumes, self._changes, self._elevation,
                        self._thermal, self._issues, self._photos, self._surveys, self._notes):
            story += section()
        document.build(story, canvasmaker=canvas_class)
        return buffer.getvalue()

    # Data

    @property
    def measurements(self):
        return self.report.get('measurements') or []

    @property
    def surveys(self):
        return self.report.get('surveys') or []

    @property
    def issues(self):
        def order(issue):
            priority = issue.get('priority')
            return PRIORITY_ORDER.index(priority) if priority in PRIORITY_ORDER else len(PRIORITY_ORDER)
        return sorted(self.report['open_issues'], key=order)

    def _map(self, task_id, asset, **kwargs):
        key = (str(task_id), asset)
        if key not in self.maps:
            task = self.tasks.get(key[0])
            self.maps[key] = task_map(task, asset, **kwargs) if task is not None else None
        return self.maps[key]

    def _latest(self, asset):
        """Latest survey with this kind of map, and the map"""
        for survey in self.surveys:
            if asset in survey['available_assets']:
                result = self._map(survey['id'], asset, **self._map_options(asset))
                if result is not None:
                    return survey, result
        return None, None

    @staticmethod
    def _map_options(asset):
        return {'ramp': THERMAL_RAMP, 'hillshade': False} if asset.startswith('thermal') else {}

    # Cover and page header

    def _draw_cover(self, canvas, document):
        report = self.report
        brand = self.brand
        canvas.saveState()

        top = PAGE_HEIGHT - 18 * mm
        logo_width = brand.draw_logo(canvas, MARGIN, top, 70 * mm, 22 * mm)
        x = MARGIN + (logo_width + 5 * mm if logo_width else 0)
        canvas.setFillColor(INK)
        canvas.setFont(FONT_BOLD, 15)
        canvas.drawString(x, top - 9 * mm, _fit(brand.name or '', FONT_BOLD, 15, PAGE_WIDTH - MARGIN - x))
        if brand.website:
            canvas.setFillColor(MUTED)
            canvas.setFont(FONT, 9.5)
            website = re.sub(r'^https?://|/+$', '', brand.website)
            canvas.drawString(x, top - 14.5 * mm, _fit(website, FONT, 9.5, PAGE_WIDTH - MARGIN - x))

        picture_top, picture_bottom = PAGE_HEIGHT - 50 * mm, 108 * mm
        _, hero = self._latest('orthophoto.tif')
        canvas.setFillColor(brand.color)
        canvas.rect(0, 0, PAGE_WIDTH, picture_top, stroke=0, fill=1)
        if hero is not None:
            width, height = PAGE_WIDTH, picture_top - picture_bottom
            fitted = ImageOps.fit(hero.image, (1600, round(1600 * height / width)))
            canvas.drawImage(_jpeg(fitted), 0, picture_bottom, width, height)

        def paragraph(text, style, y, max_height):
            p = Paragraph(text, style)
            _, used = p.wrap(CONTENT_WIDTH, max_height)
            p.drawOn(canvas, MARGIN, y - used)
            return y - used

        light = ParagraphStyle('cover_text', parent=self.body, textColor=white, fontSize=11, leading=15)
        name = report['project']['name'] or ''
        size = 30 if len(name) <= 45 else 21 if len(name) <= 110 else 14
        y = (picture_bottom if hero is not None else picture_top) - 13 * mm
        y = paragraph(_text(report['report_template']['title']), ParagraphStyle(
            'cover_kind', parent=light, fontSize=13, leading=17), y, 20 * mm) - 1.5 * mm
        paragraph(_text(name, 255), ParagraphStyle(
            'cover_title', parent=light, fontName=FONT_BOLD, fontSize=size, leading=size * 1.15), y, 50 * mm)

        facts = []
        if self.client_name:
            facts.append(('Prepared for', self.client_name))
        facts.append(('Prepared by', brand.name or ''))
        facts.append(('Date', _date(report['generated_at'])))
        column = CONTENT_WIDTH / len(facts)
        for i, (label, value) in enumerate(facts):
            canvas.setFillColor(white)
            canvas.setFont(FONT, 9.5)
            canvas.drawString(MARGIN + i * column, 25 * mm, label)
            canvas.setFont(FONT_BOLD, 12)
            canvas.drawString(MARGIN + i * column, 19 * mm, _fit(value, FONT_BOLD, 12, column - 4 * mm))
        canvas.restoreState()

    def _draw_header(self, canvas, document):
        canvas.saveState()
        top = PAGE_HEIGHT - 9 * mm
        self.brand.draw_logo(canvas, MARGIN, top, 40 * mm, 9 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont(FONT, 8.5)
        canvas.drawRightString(PAGE_WIDTH - MARGIN, top - 6 * mm,
                               _fit(self.report['project']['name'] or '', FONT, 8.5, 110 * mm))
        canvas.setStrokeColor(self.brand.color)
        canvas.setLineWidth(1.2)
        canvas.line(MARGIN, PAGE_HEIGHT - 20.5 * mm, PAGE_WIDTH - MARGIN, PAGE_HEIGHT - 20.5 * mm)
        canvas.restoreState()

    # Building blocks

    def _section(self, title, intro=None, needed=70 * mm):
        story = [CondPageBreak(needed), Spacer(1, 3 * mm), Paragraph(title, self.heading)]
        if intro:
            story += [Paragraph(intro, self.muted), Spacer(1, 2.5 * mm)]
        return story

    def _table(self, head, rows, widths, right=()):
        cells = [[Paragraph(_text(text), self.head_right if i in right else self.head) for i, text in enumerate(head)]]
        for row in rows:
            cells.append([value if isinstance(value, (list, Flowable)) else
                          Paragraph(value, self.cell_right if i in right else self.cell)
                          for i, value in enumerate(row)])
        table = Table(cells, colWidths=[w * CONTENT_WIDTH for w in widths], repeatRows=1, splitInRow=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), self.brand.color),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('VALIGN', (0, 0), (-1, 0), 'BOTTOM'),
            ('LINEBELOW', (0, 1), (-1, -1), 0.5, LINE),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]))
        return table

    def _caption(self, text):
        return Paragraph(text, self.muted)

    @staticmethod
    def _survey_date(survey, capital=False):
        word, date = ('flown', survey['captured_on']) if survey.get('captured_on') else ('added', survey['created_at'])
        return '{} {}'.format(word.capitalize() if capital else word, _date(date))

    def _survey_name(self, survey):
        return '{}, {}'.format(_text(survey['name'], 200), self._survey_date(survey))

    # Sections

    def _summary(self):
        report = self.report
        story = self._section('Summary')
        description = _text(report['project'].get('description'), 4000)
        if description:
            story += [Paragraph(description, self.body), Spacer(1, 4 * mm)]

        latest = self.surveys[0] if self.surveys else None
        figures = [(_number(len(self.surveys)), 'Completed surveys' if len(self.surveys) != 1 else 'Completed survey')]
        if latest and latest.get('area_m2'):
            figures.append((_area(latest['area_m2']), 'Area of the latest survey'))
        if latest and latest.get('gsd_cm'):
            figures.append(('{} cm'.format(_number(latest['gsd_cm'], 1)), 'Ground size of one pixel'))
        if self.measurements:
            figures.append((_number(len(self.measurements)), 'Measurements'))
        figures.append((_number(len(report['open_issues'])), 'Open issues' if len(report['open_issues']) != 1 else 'Open issue'))
        figures = figures[:5]

        cells = [[Paragraph(value, self.figure_value), Paragraph(label, self.figure_label)] for value, label in figures]
        table = Table([cells], colWidths=[CONTENT_WIDTH / len(cells)] * len(cells))
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), SOFT),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 10),
        ]))
        return story + [table]

    def _site_map(self):
        survey, site = self._latest('orthophoto.tif')
        if site is None:
            return []
        return self._section('Site map', needed=120 * mm) + [
            MapFigure(site, max_height=165 * mm), Spacer(1, 1.5 * mm),
            self._caption('Orthophoto: {}.'.format(self._survey_name(survey))),
        ]

    def _volumes(self):
        measurements = self.measurements
        if not measurements:
            return []
        labels = {m['id']: 'M{}'.format(i) for i, m in enumerate(measurements, 1)}
        story = self._section('Volumes and measurements', needed=110 * mm)

        with_volume = [m for m in measurements if m.get('cut_m3') is not None or m.get('fill_m3') is not None]
        others = [m for m in measurements if m not in with_volume]
        surveys = {survey['id']: survey for survey in self.surveys}

        def name(m):
            text = '<b>{}</b>'.format(_text(m['name'], 255))
            if m.get('task'):
                text += '<br/><font color="#5b6672">{}</font>'.format(_text(m['task'], 200))
            if m.get('notes'):
                text += '<br/>{}'.format(_text(m['notes'], 600))
            return text

        if with_volume:
            has_weight = any(m.get('tonnage_t') is not None for m in with_volume)
            head = ['', 'Measurement', 'Area', 'Above base', 'Below base', 'Net volume']
            widths = [.07, .37, .13, .145, .145, .14]
            if has_weight:
                head.append('Weight')
                widths = [.07, .27, .12, .135, .135, .13, .14]
            rows = []
            for m in with_volume:
                row = [labels[m['id']], name(m), _area(m.get('area_m2')), _quantity(m.get('cut_m3'), 'm³'),
                       _quantity(m.get('fill_m3'), 'm³'), '<b>{}</b>'.format(_quantity(m.get('net_m3'), 'm³'))]
                if has_weight:
                    weight = _quantity(m.get('tonnage_t'), 't')
                    if m.get('tonnage_t') is not None and m.get('density_t_m3') is not None:
                        weight += '<br/><font color="#5b6672">{:g} t/m³</font>'.format(m['density_t_m3'])
                    row.append(weight)
                rows.append(row)
            story += [self._table(head, rows, widths, right=tuple(range(2, len(head)))), Spacer(1, 2 * mm)]

            methods = {}
            for m in with_volume:
                methods.setdefault(m.get('base_method') or '', []).append(labels[m['id']])
            bases = '; '.join('{}: {}'.format(BASE_METHODS.get(method, 'Not recorded'), ', '.join(ids))
                              for method, ids in methods.items())
            note = ('Above base is the material over the base surface, below base is the space under it, '
                    'and net volume is the first minus the second. Base surface used: {}.'.format(_text(bases, 4000)))
            if has_weight:
                note += ' Weight is the volume above the base multiplied by the density shown.'
            story.append(self._caption(note))

        if others:
            if with_volume:
                story.append(Paragraph('Distances and areas', self.subheading))
            rows = []
            for m in others:
                size = []
                if m.get('area_m2'):
                    size.append('Area {}'.format(_area(m['area_m2'])))
                if m.get('length_m'):
                    size.append('{} {}'.format('Perimeter' if m['type'] == 'polygon' else 'Length',
                                               _quantity(m['length_m'], 'm')))
                if m['type'] == 'point':
                    lon, lat = m['geometry']['coordinates'][:2]
                    size.append('{:.6f}, {:.6f}'.format(lat, lon))
                rows.append([labels[m['id']], name(m), '<br/>'.join(size) or '–'])
            story.append(self._table(['', 'Measurement', 'Size'], rows, [.07, .58, .35]))

        # One map for each survey that was measured
        groups = {}
        for m in measurements:
            groups.setdefault(m.get('task_id'), []).append(m)
        ordered = [task_id for task_id in surveys if task_id in groups]
        for task_id in ordered[:MAX_MEASUREMENT_MAPS]:
            report_map = self._map(task_id, 'orthophoto.tif')
            if report_map is None:
                continue
            figure = MapFigure(report_map, [
                Mark(labels[m['id']], m['geometry'], MEASUREMENT_COLOR, INK) for m in groups[task_id]
            ], max_height=135 * mm)
            if figure.placed:
                story += [Spacer(1, 4 * mm), KeepTogether([
                    figure, Spacer(1, 1.5 * mm),
                    self._caption('Measurements on {}.'.format(self._survey_name(surveys[task_id]))),
                ])]
        if len(ordered) > MAX_MEASUREMENT_MAPS:
            story.append(self._caption('Maps are shown for the {} latest of {} measured surveys.'.format(
                MAX_MEASUREMENT_MAPS, len(ordered))))
        return story

    def _changes(self):
        run = self.report.get('monitoring_run')
        if not run:
            return []
        current, baseline = run['current_task'], run['baseline_task']
        changes = run.get('volume_changes') or []
        story = self._section('Change since the earlier survey', '{}, compared with {}.'.format(
            _text(current['name'], 200), _text(baseline['name'], 200)), needed=(190 if changes else 50) * mm)

        if changes:
            names = {
                'dsm': '<b>Surface</b><br/><font color="#5b6672">With buildings, plants and machines</font>',
                'dtm': '<b>Bare ground</b><br/><font color="#5b6672">Estimated without objects</font>',
            }
            rows = [[
                names[c['surface']], _quantity(c['added_m3'], 'm³'), _quantity(c['removed_m3'], 'm³'),
                '<b>{}</b>'.format(_quantity(c['net_m3'], 'm³')), _area(c.get('changed_area_m2')),
            ] for c in changes]
            story += [self._table(['Compared', 'Added', 'Removed', 'Net change', 'Area changed'], rows,
                                  [.36, .16, .16, .16, .16], right=(1, 2, 3, 4)), Spacer(1, 2 * mm)]
            thresholds = {c['noise_threshold_m'] for c in changes if c.get('noise_threshold_m')}
            if len(thresholds) == 1:
                story.append(self._caption('Height differences of {:g} cm or less are not counted, because they can be '
                                           'survey error.'.format(round(thresholds.pop() * 100, 1))))
        else:
            story.append(Paragraph('No volume is given for this comparison, because elevation data in meters '
                                   'is not available for both surveys.', self.body))

        for change in changes[:1]:
            figure = self._change_map(current['id'], baseline['id'], change['surface'])
            if figure is not None:
                story += [Spacer(1, 3 * mm), KeepTogether([figure, Spacer(1, 1.5 * mm), self._caption(
                    'Height change of the {} on the latest orthophoto. Stronger color means a larger change.'.format(
                        'surface' if change['surface'] == 'dsm' else 'bare ground'))])]
        return story

    def _change_map(self, current_id, baseline_id, surface):
        current, baseline = self.tasks.get(current_id), self.tasks.get(baseline_id)
        base = self._map(current_id, 'orthophoto.tif')
        if current is None or baseline is None or base is None:
            return None
        try:
            path = monitoring_layer_path(current, baseline, '{}_delta'.format(surface))
            drawn = overlay_raster(base, path)
        except MonitoringError:
            # The comparison was cleared after it was published
            return None
        except Exception as e:
            logger.warning("Cannot draw the change map in the report: {}".format(e))
            return None
        return MapFigure(drawn, max_height=130 * mm, legend={'colors': [
            (Color(46 / 255, 160 / 255, 67 / 255), 'Higher than before'),
            (Color(215 / 255, 48 / 255, 39 / 255), 'Lower than before'),
        ]})

    def _elevation(self):
        survey, elevation = self._latest('dsm.tif')
        label = 'Surface heights, with buildings and plants'
        if elevation is None:
            survey, elevation = self._latest('dtm.tif')
            label = 'Ground heights'
        if elevation is None or elevation.value_range is None:
            return []
        low, high = elevation.value_range
        return self._section('Elevation', needed=120 * mm) + [
            MapFigure(elevation, max_height=150 * mm, legend={
                'ramp': ELEVATION_RAMP, 'labels': ('{} m'.format(_number(low, 1)), '{} m'.format(_number(high, 1))),
            }),
            self._caption('{}: {}. The heights use the reference of the survey, which may differ from '
                          'heights above sea level.'.format(label, self._survey_name(survey))),
        ]

    def _thermal(self):
        survey, thermal = self._latest('thermal_orthophoto.tif')
        if thermal is None:
            return []
        legend = None
        if thermal.value_range is not None:
            legend = {'ramp': THERMAL_RAMP, 'labels': ('Cooler', 'Warmer')}
        return self._section('Thermal map', needed=120 * mm) + [
            MapFigure(thermal, max_height=150 * mm, legend=legend), Spacer(1, 1.5 * mm),
            self._caption('Thermal orthophoto: {}.'.format(self._survey_name(survey))),
        ]

    def _issues(self):
        issues = self.issues
        finished = sum(self.report['summary']['issues'].get(key, 0) for key in ('resolved', 'closed'))
        intro = '{} open, {} resolved or closed.'.format(len(issues), finished)
        if not issues:
            return self._section('Issues', intro, needed=40 * mm) + [Paragraph('There are no open issues.', self.body)]

        statuses, types, priorities = (dict(choices) for choices in (
            models.ProjectIssue.STATUS_CHOICES, models.ProjectIssue.ISSUE_TYPE_CHOICES,
            models.ProjectIssue.PRIORITY_CHOICES))
        marks = [Mark(str(i), issue.get('geometry'), PRIORITY_COLORS.get(issue['priority'], MUTED))
                 for i, issue in enumerate(issues, 1)]

        _, site = self._latest('orthophoto.tif')
        figure = MapFigure(site, marks, max_height=120 * mm) if site is not None else None
        has_map = figure is not None and bool(figure.placed)
        story = self._section('Issues', intro, needed=figure.height + 60 * mm if has_map else 60 * mm)
        if has_map:
            caption = 'The numbers are those of the table.'
            if len(figure.placed) < len(issues):
                caption += ' {} of {} issues have a position on this map.'.format(len(figure.placed), len(issues))
            story += [KeepTogether([figure, Spacer(1, 1.5 * mm), self._caption(caption)]), Spacer(1, 4 * mm)]

        rows = []
        for i, issue in enumerate(issues, 1):
            text = '<b>{}</b>'.format(_text(issue['title'], 255))
            if issue.get('description'):
                text += '<br/>{}'.format(_text(issue['description']))
            if issue.get('task'):
                text += '<br/><font color="#5b6672">{}</font>'.format(_text(issue['task'], 200))
            color = PRIORITY_COLORS.get(issue['priority'], MUTED)
            rows.append([
                str(i), text, _text(types.get(issue['issue_type'], issue['issue_type'])),
                '<font color="#{}"><b>{}</b></font>'.format(
                    color.hexval()[2:], _text(priorities.get(issue['priority'], issue['priority']))),
                _text(statuses.get(issue['status'], issue['status'])),
            ])
        return story + [self._table(['', 'Issue', 'Type', 'Priority', 'Status'], rows, [.06, .55, .14, .12, .13])]

    def _photos(self):
        listed = self.report.get('field_photos') or []
        photos = {photo.id: photo for photo in self.project.field_photos.all()}
        gap = 5 * mm
        width = (CONTENT_WIDTH - gap) / 2
        height = width * 0.68
        cells = []
        for item in listed:
            if len(cells) == MAX_FIELD_PHOTOS:
                break
            photo = photos.get(item['id'])
            if photo is None:
                continue
            try:
                with Image.open(photo.image.path) as image:
                    image.draft('RGB', (1600, 1600))
                    picture = ImageOps.fit(ImageOps.exif_transpose(image).convert('RGB'),
                                           (1000, round(1000 * height / width)))
            except Exception as e:
                logger.warning("Cannot show field photo {} in the report: {}".format(photo.id, e))
                continue
            text = '<b>{}</b>'.format(_text(item['name'], 200))
            if item.get('captured_at'):
                text += ', {}'.format(_date(item['captured_at']))
            if item.get('description'):
                text += '<br/>{}'.format(_text(item['description'], 400))
            cells.append([PhotoCell(picture, width, height), Spacer(1, 1.5 * mm), Paragraph(text, self.cell)])
        if not cells:
            return []

        story = self._section('Field photos', needed=height + 45 * mm)
        for i in range(0, len(cells), 2):
            row = cells[i:i + 2] + [''] * (2 - len(cells[i:i + 2]))
            table = Table([[row[0], '', row[1]]], colWidths=[width, gap, width])
            table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0), ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 0), ('BOTTOMPADDING', (0, 0), (-1, -1), 12),
            ]))
            story.append(table)
        if len(listed) > len(cells):
            story.append(self._caption('{} of {} photos are shown.'.format(len(cells), len(listed))))
        return story

    def _accuracy(self, survey):
        accuracy = survey.get('accuracy')
        if not accuracy:
            return 'Not measured on the ground' if survey.get('has_statistics') else 'Not recorded'
        values = []
        for key, label in (('horizontal', 'horizontal'), ('vertical', 'vertical')):
            if accuracy.get(key) is not None:
                values.append('{} cm {}'.format(_number(accuracy[key] * 100, 1), label))
        if not values:
            values.append('{} cm average'.format(_number(accuracy['average'] * 100, 1)))
        source = 'checkpoints' if accuracy['source'] == 'checkpoints' else 'control points'
        return '{}<br/><font color="#5b6672">error at {}</font>'.format(', '.join(values), source)

    def _surveys(self):
        if not self.surveys:
            return []
        rows = [[
            '<b>{}</b><br/><font color="#5b6672">{}</font>'.format(
                _text(survey['name'], 200), self._survey_date(survey, capital=True)),
            _number(survey.get('images_count') or 0) if survey.get('images_count') else '–',
            _area(survey.get('area_m2')),
            '{} cm'.format(_number(survey['gsd_cm'], 1)) if survey.get('gsd_cm') else '–',
            self._accuracy(survey),
        ] for survey in self.surveys]
        return self._section('Surveys', needed=50 * mm) + [
            self._table(['Survey', 'Photos', 'Area', 'Pixel size', 'Position accuracy'], rows,
                        [.36, .1, .14, .13, .27], right=(1, 2, 3))]

    def _notes(self):
        story = self._section('Notes', needed=45 * mm)
        return story + [Paragraph(_text(item), self.bullet, bulletText='•')
                        for item in self.report['report_template']['caveats']]


def render_progress_report_pdf(project, report, client_name=''):
    return ReportPdf(project, report, client_name).build()
