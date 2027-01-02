import math

from rest_framework import exceptions, permissions, serializers, viewsets

from app import models
from app.api.permissions import ProjectPermissionPolicy
from app.models.project_measurement import validate_measurement_geometry


class ProjectMeasurementSerializer(serializers.ModelSerializer):
    created_by = serializers.ReadOnlyField(source='created_by.username')
    task_name = serializers.ReadOnlyField(source='task.name')

    NON_NEGATIVE_FIELDS = ('length_m', 'area_m2', 'cut_m3', 'fill_m3', 'density_t_m3')
    NUMBER_FIELDS = NON_NEGATIVE_FIELDS + ('net_m3',)

    class Meta:
        model = models.ProjectMeasurement
        fields = (
            'id',
            'project',
            'task',
            'task_name',
            'name',
            'notes',
            'measurement_type',
            'geometry',
            'length_m',
            'area_m2',
            'cut_m3',
            'fill_m3',
            'net_m3',
            'base_method',
            'density_t_m3',
            'tonnage_t',
            'created_by',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('project', 'measurement_type', 'tonnage_t', 'created_by', 'created_at', 'updated_at')

    def validate_task(self, task):
        project = self.context.get('project')
        if task is not None and project is not None and task.project_id != project.id:
            raise serializers.ValidationError("Task must belong to this project.")
        return task

    def validate_geometry(self, geometry):
        try:
            validate_measurement_geometry(geometry)
        except Exception as e:
            raise serializers.ValidationError(getattr(e, 'messages', [str(e)]))
        return geometry

    def validate(self, attrs):
        for field in self.NUMBER_FIELDS:
            value = attrs.get(field)
            if value is None:
                continue
            if not math.isfinite(value):
                raise serializers.ValidationError({field: "Must be a finite number."})
            if field in self.NON_NEGATIVE_FIELDS and value < 0:
                raise serializers.ValidationError({field: "Must not be negative."})

        def current(field):
            if field in attrs:
                return attrs[field]
            return getattr(self.instance, field, None) if self.instance is not None else None

        cut = current('cut_m3')
        fill = current('fill_m3')
        density = current('density_t_m3')

        # Derived values are computed here, so that they always agree with their inputs
        if cut is not None and fill is not None:
            attrs['net_m3'] = cut - fill
        attrs['tonnage_t'] = cut * density if cut is not None and density is not None else None
        return attrs


class ProjectMeasurementViewSet(viewsets.ModelViewSet):
    """
    Measurements saved with a project: everyone who can see the project can
    read them, people who can change the project can add, edit and delete them.
    """
    serializer_class = ProjectMeasurementSerializer
    permission_classes = (permissions.AllowAny,)
    filter_backends = ()
    pagination_class = None

    def get_project(self, change=False):
        perms = ProjectPermissionPolicy.CHANGE if change else ProjectPermissionPolicy.VIEW
        return ProjectPermissionPolicy.get_project(self.request, self.kwargs.get('project_pk'), perms)

    def get_queryset(self):
        project = self.get_project()
        queryset = models.ProjectMeasurement.objects.filter(project=project).select_related(
            'project', 'task', 'created_by'
        )

        task_id = self.request.query_params.get('task')
        if task_id:
            queryset = queryset.filter(task_id=task_id)

        return queryset

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['project'] = self.get_project(change=self.request.method not in ('GET', 'HEAD', 'OPTIONS'))
        return context

    def perform_create(self, serializer):
        project = self.get_project(change=True)
        if not self.request.user.is_authenticated:
            # A measurement needs an author, also on projects that visitors can edit
            raise exceptions.NotAuthenticated()
        serializer.save(project=project, created_by=self.request.user)

    def perform_update(self, serializer):
        self.get_project(change=True)
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        self.get_project(change=True)
        return super().destroy(request, *args, **kwargs)
