import mimetypes

from django.http import FileResponse
from rest_framework import exceptions
from rest_framework.reverse import reverse


def project_file_url(view_name, obj, request):
    """
    Project files are not served from /media/, because they need permission checks
    """
    return reverse(view_name, kwargs={'project_pk': obj.project_id, 'pk': obj.pk}, request=request)


def project_file_response(field_file, filename, as_attachment=False):
    try:
        stream = field_file.open('rb')
    except (FileNotFoundError, ValueError):
        raise exceptions.NotFound()

    # Never let the browser guess, uploads could contain scripts
    response = FileResponse(stream, as_attachment=as_attachment, filename=filename,
                            content_type=mimetypes.guess_type(field_file.name)[0] or 'application/octet-stream')
    response['X-Content-Type-Options'] = 'nosniff'
    return response
