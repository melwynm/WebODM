import app.models.project_design_overlay
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('app', '0064_projectmeasurement'),
    ]

    operations = [
        migrations.AddField(
            model_name='projectdesignoverlay',
            name='epsg',
            field=models.PositiveIntegerField(blank=True, help_text="Coordinate system of the file (EPSG code), for files that don't have their own such as DXF", null=True),
        ),
        migrations.AddField(
            model_name='projectdesignoverlay',
            name='map_file',
            field=models.FileField(blank=True, editable=False, help_text="GeoJSON made from the file, for files the browser can't read", upload_to=app.models.project_design_overlay.design_overlay_upload_path),
        ),
        migrations.AddField(
            model_name='projectdesignoverlay',
            name='details',
            field=models.JSONField(blank=True, default=dict, editable=False, help_text='Layers, heights and position found in the file'),
        ),
    ]
