import math
import os

from django.utils.translation import gettext_lazy as _
from rest_framework import exceptions, serializers
from rest_framework.response import Response

from app.api.permissions import ProjectPermissionPolicy
from app.api.throttling import AnonJobsThrottle
from app.models import ProjectDesignOverlay
from app.plugins.views import TaskView
from app.plugins.worker import run_function_async
from app.services.monitoring.common import terrain_noise_threshold

MAX_POINTS = 5000


def run_design_comparison(**kwargs):
    # Runs in the worker: everything is imported here
    from app.services.design_drawings import DesignError
    from app.services.design_surfaces import compare_with_design

    try:
        return {'output': compare_with_design(**kwargs)}
    except DesignError as e:
        return {'error': str(e)}
    except Exception as e:
        return {'error': "Cannot compare with the design: {}".format(e)}


def run_elevation_profile(**kwargs):
    from app.services.design_drawings import DesignError
    from app.services.design_surfaces import elevation_profile

    try:
        return {'output': elevation_profile(**kwargs)}
    except DesignError as e:
        return {'error': str(e)}
    except Exception as e:
        return {'error': "Cannot compute the profile: {}".format(e)}


class DesignRequestSerializer(serializers.Serializer):
    geometry = serializers.JSONField(help_text="GeoJSON Polygon (comparison) or LineString (profile), in longitude and latitude")
    overlay = serializers.IntegerField(required=False, allow_null=True, help_text="ID of a design overlay of the project")
    layer = serializers.CharField(required=False, allow_blank=True, default='', help_text="Layer of the design to use, empty for all")
    surface = serializers.ChoiceField(choices=('dsm', 'dtm'), default='dsm', help_text="Elevation model of the survey to compare")
    survey_heights = serializers.ChoiceField(choices=('same', 'gps'), default='same', help_text="\"gps\" when the survey has ellipsoidal heights and the design has heights above sea level")
    offset = serializers.FloatField(default=0.0, min_value=-10000, max_value=10000, help_text="Meters added to the heights of the design")
    tolerance = serializers.FloatField(required=False, min_value=0, max_value=100, help_text="Height differences up to this (meters) are not earth to move")

    geometry_type = None

    def validate_geometry(self, value):
        try:
            if value.get('type') == 'Feature':
                value = value['geometry']
            if value['type'] != self.geometry_type:
                raise ValueError()
            points = value['coordinates'][0] if self.geometry_type == 'Polygon' else value['coordinates']
            points = [[float(p[0]), float(p[1])] for p in points]
        except (AttributeError, KeyError, IndexError, TypeError, ValueError):
            raise serializers.ValidationError(_("Invalid geometry"))
        if not 2 <= len(points) <= MAX_POINTS or not all(math.isfinite(v) and abs(v) <= 360 for p in points for v in p):
            raise serializers.ValidationError(_("Invalid geometry"))
        return points


class ComparisonRequestSerializer(DesignRequestSerializer):
    geometry_type = 'Polygon'


class ProfileRequestSerializer(DesignRequestSerializer):
    geometry_type = 'LineString'


class DesignTaskView(TaskView):
    throttle_classes = (AnonJobsThrottle, )

    def get_design(self, task, data):
        if not data.get('overlay'):
            return None
        # A public map doesn't make the designs of the project public
        project = ProjectPermissionPolicy.get_project(self.request, task.project_id, ProjectPermissionPolicy.VIEW)
        overlay = ProjectDesignOverlay.objects.filter(project=project, pk=data['overlay']).first()
        if overlay is None or not overlay.file:
            raise exceptions.NotFound()
        return {
            'path': os.path.abspath(overlay.file.path),
            'extension': overlay.extension,
            'epsg': overlay.epsg,
            'layer': data['layer'] or None,
        }

    def dems(self, task):
        return {name: os.path.abspath(task.get_asset_download_path(name + '.tif'))
                for name in ('dsm', 'dtm') if getattr(task, name + '_extent') is not None}


class TaskDesignComparison(DesignTaskView):
    def post(self, request, pk=None):
        task = self.get_and_check_task(request, pk)
        serializer = ComparisonRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        dem = self.dems(task).get(data['surface'])
        if dem is None:
            return Response({'error': _("This survey has no ground model (DTM). Choose the surface (DSM).") if data['surface'] == 'dtm' and self.dems(task)
                                      else _("This survey has no surface model (DSM). Process it again with the \"dsm\" option turned on.")})
        design = self.get_design(task, data)
        if design is None:
            return Response({'error': _("Choose a design to compare with.")})

        result = run_function_async(run_design_comparison, dem_path=dem, polygon=data['geometry'], design=design,
                                    survey_heights=data['survey_heights'], offset=data['offset'],
                                    tolerance=data.get('tolerance', terrain_noise_threshold()))
        return Response({'celery_task_id': result.task_id})


class TaskElevationProfile(DesignTaskView):
    def post(self, request, pk=None):
        task = self.get_and_check_task(request, pk)
        serializer = ProfileRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        dems = self.dems(task)
        if not dems:
            return Response({'error': _("This survey has no elevation model. Process it again with the \"dsm\" option turned on.")})

        result = run_function_async(run_elevation_profile, dems=dems, line=data['geometry'], design=self.get_design(task, data),
                                    survey_heights=data['survey_heights'], offset=data['offset'])
        return Response({'celery_task_id': result.task_id})
