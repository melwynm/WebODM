import json
import zipfile

from django.utils.translation import gettext_lazy as _
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action

from app import models
from app.api.permissions import ProjectPermissionPolicy
from app.api.project_files import project_file_response, project_file_url


class ProjectDesignOverlaySerializer(serializers.ModelSerializer):
    created_by = serializers.ReadOnlyField(source='created_by.username')
    file_url = serializers.SerializerMethodField()
    extension = serializers.ReadOnlyField()
    is_map_overlay = serializers.ReadOnlyField()

    class Meta:
        model = models.ProjectDesignOverlay
        fields = (
            'id',
            'project',
            'name',
            'description',
            'file',
            'file_url',
            'source_filename',
            'extension',
            'is_map_overlay',
            'created_by',
            'created_at',
            'updated_at',
        )
        read_only_fields = (
            'project',
            'file_url',
            'source_filename',
            'extension',
            'is_map_overlay',
            'created_by',
            'created_at',
            'updated_at',
        )
        extra_kwargs = {'name': {'required': False}} # taken from the file

    def get_file_url(self, obj):
        if not obj.file:
            return ''
        return project_file_url('projects-design-overlays-download', obj, self.context.get('request'))

    def to_representation(self, obj):
        data = super().to_representation(obj)
        data['file'] = data['file_url']
        return data

    def validate_file(self, file_obj):
        # The map can't show a broken file, so say it now
        extension = file_obj.name.lower().rsplit('.', 1)[-1]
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
        file_obj.seek(0)
        return file_obj

    def validate(self, attrs):
        file_obj = attrs.get('file') or getattr(self.instance, 'file', None)
        name = attrs.get('name')
        if not name and file_obj:
            attrs['name'] = file_obj.name.rsplit('/', 1)[-1].rsplit('.', 1)[0]
        return attrs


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
        project = self.get_project(change=True)
        file_obj = serializer.validated_data.get('file')
        serializer.save(
            project=project,
            created_by=self.request.user,
            source_filename=getattr(file_obj, 'name', ''),
        )

    def perform_update(self, serializer):
        self.get_project(change=True)
        serializer.save()

    @action(detail=True, methods=['get'])
    def download(self, request, *args, **kwargs):
        overlay = self.get_object()
        return project_file_response(overlay.file, overlay.source_filename, as_attachment=True)

    def destroy(self, request, *args, **kwargs):
        self.get_project(change=True)
        return super().destroy(request, *args, **kwargs)
