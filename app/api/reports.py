from django.http import HttpResponse
from rest_framework.renderers import BaseRenderer, BrowsableAPIRenderer, JSONRenderer, StaticHTMLRenderer
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from app.api.permissions import ProjectPermissionPolicy
from app.services.delivery_exports import safe_bundle_name
from app.services.project_reports import build_project_progress_report, render_progress_report_html
from app.services.report_pdf import render_progress_report_pdf


class PDFRenderer(BaseRenderer):
    """Lets ?format=pdf reach the view, which returns the file itself"""
    media_type = 'application/pdf'
    format = 'pdf'
    charset = None
    render_style = 'binary'

    def render(self, data, accepted_media_type=None, renderer_context=None):
        # Only errors get here
        return JSONRenderer().render(data)


REPORT_RENDERERS = (JSONRenderer, BrowsableAPIRenderer, StaticHTMLRenderer, PDFRenderer)


def progress_report_response(request, project, report):
    """The report as JSON data, as a web page (?format=html) or as a PDF file (?format=pdf)"""
    fmt = (request.query_params.get("format") or "").lower()

    if fmt == "html":
        return HttpResponse(render_progress_report_html(report), content_type="text/html; charset=utf-8")

    if fmt == "pdf":
        pdf = render_progress_report_pdf(project, report, client_name=request.query_params.get("client", ""))
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = 'inline; filename="{}-report.pdf"'.format(
            safe_bundle_name(project.name, "project"))
        return response

    return Response(report)


class ProjectProgressReport(APIView):
    permission_classes = (AllowAny,)
    renderer_classes = REPORT_RENDERERS

    def get(self, request, project_pk=None):
        project = ProjectPermissionPolicy.get_project(request, project_pk)
        report = build_project_progress_report(project, template=request.query_params.get("template"))
        return progress_report_response(request, project, report)
