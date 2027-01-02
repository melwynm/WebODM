import json
import math
import os
import shutil
import tempfile
import zipfile

from django.conf import settings
from django.core.files.base import ContentFile
from django.utils.translation import gettext_lazy as _
from rest_framework import exceptions, permissions, serializers, viewsets
from rest_framework.decorators import action

from app import models
from app.api.permissions import ProjectPermissionPolicy
from app.api.project_files import project_file_response, project_file_url
from app.services.design_drawings import DesignError, inspect_design

MAX_DRAWING_SIZE = 100 * 1024 * 1024
# A drawing this far from all surveys of the project has the wrong coordinate system
FAR_AWAY_METERS = 10000


def file_extension(filename):
    return os.path.splitext(filename or '')[1].lower().lstrip('.')


def project_epsg(project):
    return project.task_set.filter(epsg__isnull=False).order_by('-created_at').values_list('epsg', flat=True).first()


def distance_to_surveys(project, extent):
    """
    Distance in meters between a [west, south, east, north] box and the nearest survey, or None
    """
    west, south, east, north = extent
    nearest = None
    for survey in project.task_set.values_list('orthophoto_extent', 'dsm_extent', 'dtm_extent'):
        survey = next((e for e in survey if e is not None), None)
        if survey is None:
            continue
        w, s, e, n = survey.extent
        dx = max(w - east, west - e, 0) * 111320 * math.cos(math.radians((s + n) / 2))
        dy = max(s - north, south - n, 0) * 110574
        distance = math.hypot(dx, dy)
        nearest = distance if nearest is None else min(nearest, distance)
    return nearest


def inspect_upload(file_obj, extension, epsg):
    """
    :param file_obj uploaded or stored file
    """
    os.makedirs(settings.MEDIA_TMP, exist_ok=True)
    tmpdir = tempfile.mkdtemp('_design', dir=settings.MEDIA_TMP)
    try:
        # GDAL needs a file with the right extension
        path = os.path.join(tmpdir, 'design.' + extension)
        file_obj.seek(0)
        with open(path, 'wb') as f:
            shutil.copyfileobj(file_obj, f)
        file_obj.seek(0)
        return inspect_design(path, extension, epsg)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


class ProjectDesignOverlaySerializer(serializers.ModelSerializer):
    created_by = serializers.ReadOnlyField(source='created_by.username')
    file_url = serializers.SerializerMethodField()
    map_url = serializers.SerializerMethodField()
    extension = serializers.ReadOnlyField()
    is_map_overlay = serializers.ReadOnlyField()
    details = serializers.SerializerMethodField()

    class Meta:
        model = models.ProjectDesignOverlay
        fields = (
            'id',
            'project',
            'name',
            'description',
            'file',
            'file_url',
            'map_url',
            'source_filename',
            'extension',
            'is_map_overlay',
            'epsg',
            'details',
            'created_by',
            'created_at',
            'updated_at',
        )
        read_only_fields = (
            'project',
            'file_url',
            'map_url',
            'source_filename',
            'extension',
            'is_map_overlay',
            'details',
            'created_by',
            'created_at',
            'updated_at',
        )
        extra_kwargs = {'name': {'required': False}} # taken from the file

    def get_file_url(self, obj):
        if not obj.file:
            return ''
        return project_file_url('projects-design-overlays-download', obj, self.context.get('request'))

    def get_map_url(self, obj):
        if not obj.map_file:
            return self.get_file_url(obj)
        return project_file_url('projects-design-overlays-map', obj, self.context.get('request'))

    def get_details(self, obj):
        if not obj.details and obj.file:
            # Uploaded before the files were inspected
            try:
                with obj.file.open('rb') as f:
                    obj.details, _geojson = inspect_upload(f, obj.extension, obj.epsg)
            except (DesignError, OSError) as e:
                obj.details = {'layers': [], 'has_heights': False, 'error': str(e)}
            models.ProjectDesignOverlay.objects.filter(pk=obj.pk).update(details=obj.details)
        return obj.details

    def to_representation(self, obj):
        data = super().to_representation(obj)
        data['file'] = data['file_url']
        return data

    def validate_file(self, file_obj):
        # The map can't show a broken file, so say it now
        extension = file_extension(file_obj.name)
        if extension in ('geojson', 'json'):
            try:
                valid = isinstance(json.loads(file_obj.read().decode('utf-8-sig')).get('type'), str)
            except (ValueError, AttributeError, RecursionError):
                valid = False
            if not valid:
                raise serializers.ValidationError(_("This is not a valid GeoJSON file."))
        elif extension == 'zip':
            try:
                with zipfile.ZipFile(file_obj) as z:
                    valid = any(name.lower().endswith('.shp') for name in z.namelist())
            except zipfile.BadZipFile:
                valid = False
            if not valid:
                raise serializers.ValidationError(_("This is not a zipped Shapefile."))
        elif extension == 'dxf' and file_obj.size > MAX_DRAWING_SIZE:
            raise serializers.ValidationError(_("This drawing is bigger than 100 MB. Export only the layers you need."))
        file_obj.seek(0)
        return file_obj

    def validate_epsg(self, value):
        # An empty value means the one of the surveys
        return value or None

    def validate(self, attrs):
        uploaded = attrs.get('file')
        file_obj = uploaded or getattr(self.instance, 'file', None)
        name = attrs.get('name')
        if not name and not self.instance and file_obj:
            attrs['name'] = os.path.splitext(os.path.basename(file_obj.name))[0]

        if uploaded or 'epsg' in attrs:
            self.inspect(attrs, uploaded)
        return attrs

    def inspect(self, attrs, uploaded):
        extension = file_extension(uploaded.name) if uploaded else self.instance.extension
        drawing = extension == 'dxf'
        epsg = attrs.get('epsg', getattr(self.instance, 'epsg', None))
        if drawing and not epsg:
            epsg = attrs['epsg'] = project_epsg(self.context['project'])
            if not epsg:
                raise serializers.ValidationError({'epsg': _("A DXF file doesn't say where it is. Enter the EPSG code of its coordinate system, or process a survey in this project first.")})

        geojson = None
        try:
            if uploaded:
                details, geojson = inspect_upload(uploaded, extension, epsg)
            else:
                with self.instance.file.open('rb') as f:
                    details, geojson = inspect_upload(f, extension, epsg)
        except OSError:
            raise serializers.ValidationError({'file': _("The file is missing.")})
        except DesignError as e:
            if drawing:
                raise serializers.ValidationError({'file' if uploaded else 'epsg': str(e)})
            # The browser reads these files itself: only the comparison with the terrain is not available
            details = {'layers': [], 'has_heights': False, 'error': str(e)}

        if 'extent' in details:
            distance = distance_to_surveys(self.context['project'], details['extent'])
            details['far_away_m'] = round(distance) if distance is not None and distance > FAR_AWAY_METERS else None

        attrs['details'] = details
        attrs['map_file'] = ContentFile(geojson.encode('utf-8'), name='map.geojson') if geojson else ''
        if uploaded:
            attrs['source_filename'] = uploaded.name

    def update(self, instance, validated_data):
        previous = instance.map_file.name if 'map_file' in validated_data else None
        storage = instance.map_file.storage
        instance = super().update(instance, validated_data)
        if previous and previous != instance.map_file.name:
            storage.delete(previous)
        return instance


class ProjectDesignOverlayViewSet(viewsets.ModelViewSet):
    serializer_class = ProjectDesignOverlaySerializer
    permission_classes = (permissions.AllowAny,)
    filter_backends = ()

    def paginate_queryset(self, queryset):
        if self.paginator and self.request.query_params.get(self.paginator.page_query_param, None) is None:
            return None
        return super().paginate_queryset(queryset)

    def get_project(self, change=False):
        perms = ProjectPermissionPolicy.CHANGE if change else ProjectPermissionPolicy.VIEW
        return ProjectPermissionPolicy.get_project(self.request, self.kwargs.get('project_pk'), perms)

    def get_queryset(self):
        project = self.get_project()
        return models.ProjectDesignOverlay.objects.filter(project=project).select_related('project', 'created_by')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['project'] = self.get_project(change=self.request.method not in ('GET', 'HEAD', 'OPTIONS'))
        return context

    def perform_create(self, serializer):
        serializer.save(
            project=self.get_project(change=True),
            created_by=self.request.user,
        )

    def perform_update(self, serializer):
        self.get_project(change=True)
        serializer.save()

    @action(detail=True, methods=['get'])
    def download(self, request, *args, **kwargs):
        overlay = self.get_object()
        return project_file_response(overlay.file, overlay.source_filename, as_attachment=True)

    @action(detail=True, methods=['get'])
    def map(self, request, *args, **kwargs):
        overlay = self.get_object()
        if not overlay.map_file:
            raise exceptions.NotFound()
        return project_file_response(overlay.map_file, '{}.geojson'.format(overlay.name), as_attachment=True)

    def perform_destroy(self, instance):
        self.get_project(change=True)
        map_file = instance.map_file
        name, storage = map_file.name, map_file.storage
        super().perform_destroy(instance)
        if name:
            storage.delete(name)
