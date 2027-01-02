from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .project_issue import validate_geojson_geometry


def validate_measurement_geometry(value):
    if not isinstance(value, dict):
        raise ValidationError(_("Geometry must be a GeoJSON object."))
    validate_geojson_geometry(value)
    if value.get('type') not in ('Point', 'LineString', 'Polygon'):
        raise ValidationError(_("A measurement is a point, a line or a polygon."))


class ProjectMeasurement(models.Model):
    """
    A measurement made on the map and kept with the project.
    Values are always stored in meters, square meters, cubic meters and tonnes;
    the geometry is GeoJSON in longitude and latitude (EPSG:4326).
    """
    TYPE_POINT = 'point'
    TYPE_LINE = 'line'
    TYPE_POLYGON = 'polygon'

    TYPE_CHOICES = (
        (TYPE_POINT, _("Point")),
        (TYPE_LINE, _("Line")),
        (TYPE_POLYGON, _("Polygon")),
    )

    GEOMETRY_TYPES = {
        'Point': TYPE_POINT,
        'LineString': TYPE_LINE,
        'Polygon': TYPE_POLYGON,
    }

    project = models.ForeignKey('app.Project', related_name='measurements', on_delete=models.CASCADE)
    task = models.ForeignKey('app.Task', related_name='measurements', on_delete=models.SET_NULL, blank=True, null=True)
    name = models.CharField(max_length=255)
    notes = models.TextField(default='', blank=True)
    measurement_type = models.CharField(max_length=16, choices=TYPE_CHOICES, default=TYPE_POLYGON)
    geometry = models.JSONField(validators=[validate_measurement_geometry])
    length_m = models.FloatField(blank=True, null=True, help_text=_("Length of a line or perimeter of a polygon, in meters"))
    area_m2 = models.FloatField(blank=True, null=True, help_text=_("Area in square meters"))
    cut_m3 = models.FloatField(blank=True, null=True, help_text=_("Volume above the base surface, in cubic meters"))
    fill_m3 = models.FloatField(blank=True, null=True, help_text=_("Volume below the base surface, in cubic meters"))
    net_m3 = models.FloatField(blank=True, null=True, help_text=_("Cut minus fill, in cubic meters"))
    base_method = models.CharField(max_length=24, default='', blank=True)
    density_t_m3 = models.FloatField(blank=True, null=True, help_text=_("Material density in tonnes per cubic meter"))
    tonnage_t = models.FloatField(blank=True, null=True, help_text=_("Cut volume times density, in tonnes"))
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, related_name='created_project_measurements', on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if isinstance(self.geometry, dict):
            self.measurement_type = self.GEOMETRY_TYPES.get(self.geometry.get('type'), self.measurement_type)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ('-created_at',)
        verbose_name = _("Project Measurement")
        verbose_name_plural = _("Project Measurements")
