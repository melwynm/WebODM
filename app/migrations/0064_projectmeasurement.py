import app.models.project_measurement
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("app", "0063_add_project_monitoring_runs"),
    ]

    operations = [
        migrations.CreateModel(
            name="ProjectMeasurement",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=255)),
                ("notes", models.TextField(blank=True, default="")),
                ("measurement_type", models.CharField(choices=[("point", "Point"), ("line", "Line"), ("polygon", "Polygon")], default="polygon", max_length=16)),
                ("geometry", models.JSONField(validators=[app.models.project_measurement.validate_measurement_geometry])),
                ("length_m", models.FloatField(blank=True, help_text="Length of a line or perimeter of a polygon, in meters", null=True)),
                ("area_m2", models.FloatField(blank=True, help_text="Area in square meters", null=True)),
                ("cut_m3", models.FloatField(blank=True, help_text="Volume above the base surface, in cubic meters", null=True)),
                ("fill_m3", models.FloatField(blank=True, help_text="Volume below the base surface, in cubic meters", null=True)),
                ("net_m3", models.FloatField(blank=True, help_text="Cut minus fill, in cubic meters", null=True)),
                ("base_method", models.CharField(blank=True, default="", max_length=24)),
                ("density_t_m3", models.FloatField(blank=True, help_text="Material density in tonnes per cubic meter", null=True)),
                ("tonnage_t", models.FloatField(blank=True, help_text="Cut volume times density, in tonnes", null=True)),
                ("created_at", models.DateTimeField(db_index=True, default=django.utils.timezone.now)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_project_measurements", to=settings.AUTH_USER_MODEL)),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="measurements", to="app.project")),
                ("task", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="measurements", to="app.task")),
            ],
            options={
                "verbose_name": "Project Measurement",
                "verbose_name_plural": "Project Measurements",
                "ordering": ("-created_at",),
            },
        ),
    ]
