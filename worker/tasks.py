import os
import shutil
import tempfile
import traceback
import json
import socket
import uuid

import time
from threading import Event, Thread
from celery.utils.log import get_task_logger
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Count
from django.db.models import Q
from app.models import Profile
from app.models import AirTwinImportState

from app.models import Project
from app.models import Task
from nodeodm import status_codes
from nodeodm.models import ProcessingNode
from webodm import settings
from .celery import app
from worker.results import store_task_result
from app.raster_utils import export_raster as export_raster_sync, extension_for_export_format
from app.pointcloud_utils import export_pointcloud as export_pointcloud_sync
from django.utils import timezone
from datetime import timedelta
import redis

logger = get_task_logger("app.logger")
redis_client = redis.Redis.from_url(settings.CELERY_BROKER_URL)


@app.task(bind=True, ignore_result=True)
def deliver_airtwin_webhook(self, delivery_id):
    from app.services.airtwin import deliver_webhook_attempt, get_webhook_config

    result = deliver_webhook_attempt(delivery_id)
    if result["retry"]:
        raise self.retry(
            countdown=result["delay"],
            max_retries=get_webhook_config()["max_retries"],
        )
    return result

@app.task(ignore_result=True)
def update_nodes_info():
    if settings.NODE_OPTIMISTIC_MODE:
        return
    
    processing_nodes = ProcessingNode.objects.all()
    for processing_node in processing_nodes:
        processing_node.update_node_info()

        # Workaround for mysterious "webodm_node-odm-1" or "webodm-node-odm-1" hostname switcharoo on Mac
        # Technically we already check for the correct hostname during setup, 
        # but sometimes that doesn't work?
        check_hostname = 'webodm_node-odm-1'
        if processing_node.hostname == check_hostname and not processing_node.is_online():
            try:
                socket.gethostbyname(processing_node.hostname)
            except:
                # Hostname was invalid, try renaming
                processing_node.hostname = 'webodm-node-odm-1'
                processing_node.update_node_info()
                if processing_node.is_online():
                    logger.info("Found and fixed webodm_node-odm-1 hostname switcharoo")
                else:
                    processing_node.hostname = check_hostname
                processing_node.save()

@app.task(ignore_result=True)
def cleanup_projects():
    # Delete all projects that are marked for deletion
    # and that have no tasks left
    deletion_projects = Project.objects.filter(deleting=True).annotate(
        tasks_count=Count('task')
    ).filter(tasks_count=0)
    for p in deletion_projects:
        p.delete()     

    # Delete projects that have no tasks and are owned by users with
    # no disk quota
    if settings.CLEANUP_EMPTY_PROJECTS is not None:
        empty_projects = Project.objects.filter(
            owner__profile__quota=0,
            created_at__lte=timezone.now() - timedelta(hours=settings.CLEANUP_EMPTY_PROJECTS)
        ).annotate(
            tasks_count=Count('task')
        ).filter(tasks_count=0)
        for p in empty_projects:
            p.delete()


@app.task(ignore_result=True)
def cleanup_tasks():
    # Delete tasks that are older than 
    if settings.CLEANUP_PARTIAL_TASKS is None:
        return
    
    tasks_to_delete = Task.objects.filter(partial=True, created_at__lte=timezone.now() - timedelta(hours=settings.CLEANUP_PARTIAL_TASKS))
    for t in tasks_to_delete:
        logger.info("Cleaning up partial task {}".format(t))
        t.delete()

@app.task(ignore_result=True)
def cleanup_tmp_directory():
    # Delete files and folder in the tmp directory that are
    # older than 24 hours
    tmpdir = settings.MEDIA_TMP
    time_limit = 60 * 60 * 24

    for f in os.listdir(tmpdir):
        now = time.time()
        filepath = os.path.join(tmpdir, f)
        modified = os.stat(filepath).st_mtime
        if modified < now - time_limit:
            if os.path.isfile(filepath):
                os.remove(filepath)
            else:
                shutil.rmtree(filepath, ignore_errors=True)

            logger.info('Cleaned up: %s (%s)' % (filepath, modified))


@app.task(ignore_result=True)
def cleanup_cache_directory():
    # Delete files and folder in the task_assets folder after 30 days
    task_assets_cache = os.path.join(settings.MEDIA_CACHE, "task_assets")
    time_limit = 60 * 60 * 24 * 30

    if os.path.isdir(task_assets_cache):
        for f in os.listdir(task_assets_cache):
            now = time.time()
            filepath = os.path.join(task_assets_cache, f)
            modified = os.stat(filepath).st_mtime
            if modified < now - time_limit:
                if os.path.isfile(filepath):
                    os.remove(filepath)
                else:
                    shutil.rmtree(filepath, ignore_errors=True)

                logger.info('Cleaned up: %s (%s)' % (filepath, modified))

# Based on https://stackoverflow.com/questions/22498038/improve-current-implementation-of-a-setinterval-python/22498708#22498708
def setInterval(interval, func, *args):
    stopped = Event()
    def loop():
        while not stopped.wait(interval):
            func(*args)
    t = Thread(target=loop)
    t.daemon = True
    t.start()
    return stopped.set

# Seconds after which the lock of a worker that stopped responding is released
TASK_LOCK_TIMEOUT = 30

def acquire_task_lock(lock_id, token):
    if redis_client.set(lock_id, token, nx=True, ex=TASK_LOCK_TIMEOUT):
        return True

    # Locks always have an expiration, except those left by previous versions
    if redis_client.ttl(lock_id) == -1:
        redis_client.expire(lock_id, TASK_LOCK_TIMEOUT)
    return False

def owns_task_lock(lock_id, token):
    return redis_client.get(lock_id) == token.encode('utf-8')

def refresh_task_lock(lock_id, token):
    try:
        if owns_task_lock(lock_id, token):
            redis_client.expire(lock_id, TASK_LOCK_TIMEOUT)
    except redis.exceptions.RedisError as e:
        # Try again at the next interval
        logger.warning("Cannot refresh {}: {}".format(lock_id, str(e)))

def release_task_lock(lock_id, token):
    try:
        if owns_task_lock(lock_id, token):
            redis_client.delete(lock_id)
    except redis.exceptions.RedisError:
        # Ignore errors, the lock will expire at some point
        pass

@app.task(ignore_result=True, time_limit=settings.WORKERS_MAX_TIME_LIMIT)
def process_task(taskId):
    lock_id = 'task_lock_{}'.format(taskId)
    token = str(uuid.uuid4())

    if not acquire_task_lock(lock_id, token):
        return

    cancel_monitor = setInterval(5, refresh_task_lock, lock_id, token)

    try:
        try:
            task = Task.objects.get(pk=taskId)
        except ObjectDoesNotExist:
            logger.info("Task {} has already been deleted.".format(taskId))
            return

        try:
            task.process()
        except Exception as e:
            logger.error(
                "Uncaught error! This is potentially bad. Please report it to http://github.com/OpenDroneMap/WebODM/issues: {} {}".format(
                    e, traceback.format_exc()))
            if settings.TESTING: raise e
    finally:
        cancel_monitor()
        release_task_lock(lock_id, token)


def get_pending_tasks():
    # All tasks that have a processing node assigned
    # Or that need one assigned (via auto)
    # or tasks that need a status update
    # or tasks that have a pending action
    # no partial tasks allowed
    return Task.objects.filter(Q(processing_node__isnull=True, auto_processing_node=True, partial=False) |
                                Q(Q(status=None) | Q(status__in=[status_codes.QUEUED, status_codes.RUNNING]),
                                  processing_node__isnull=False, partial=False) |
                                Q(pending_action__isnull=False, partial=False))

@app.task(ignore_result=True)
def process_pending_tasks():
    tasks = get_pending_tasks()
    for task in tasks:
        process_task.delay(task.id)


@app.task(bind=True, time_limit=settings.WORKERS_MAX_TIME_LIMIT)
def generate_monitoring_compare(self, reference_task_id, compare_task_id, monitoring_run_id=None):
    try:
        from app.services.monitoring import ensure_monitoring_products, render_layer_payload

        reference_task = Task.objects.get(pk=reference_task_id)
        compare_task = Task.objects.get(pk=compare_task_id)

        def progress_callback(status, perc):
            self.update_state(state="PROGRESS", meta={"status": status, "progress": perc})

        metadata = ensure_monitoring_products(reference_task, compare_task, progress_callback=progress_callback)
        result = {
            'output': render_layer_payload(reference_task, compare_task, metadata)
        }

        if monitoring_run_id:
            from app.models import ProjectMonitoringRun

            ProjectMonitoringRun.objects.filter(
                pk=monitoring_run_id,
                status=ProjectMonitoringRun.STATUS_GENERATING,
                celery_task_id=self.request.id,
            ).update(
                status=ProjectMonitoringRun.STATUS_REVIEW,
                comparison_generated_at=timezone.now(),
                last_error='',
                updated_at=timezone.now(),
            )

        store_task_result(self.request.id, result)

        return result
    except Exception as e:
        if monitoring_run_id:
            from app.models import ProjectMonitoringRun

            ProjectMonitoringRun.objects.filter(
                pk=monitoring_run_id,
                status=ProjectMonitoringRun.STATUS_GENERATING,
                celery_task_id=self.request.id,
            ).update(
                status=ProjectMonitoringRun.STATUS_FAILED,
                last_error=str(e),
                updated_at=timezone.now(),
            )
        logger.error(str(e))
        return {'error': str(e)}

@app.task(bind=True, time_limit=settings.WORKERS_MAX_TIME_LIMIT)
def export_raster(self, input, **opts):
    try:
        logger.info("Exporting raster {} with options: {}".format(input, json.dumps(opts)))
        tmpfile = tempfile.mktemp('_raster.{}'.format(extension_for_export_format(opts.get('format', 'gtiff'))), dir=settings.MEDIA_TMP)
        def progress_callback(status, perc):
            self.update_state(state="PROGRESS", meta={"status": status, "progress": perc})
        
        export_raster_sync(input, tmpfile, progress_callback=progress_callback, **opts)
        result = {'file': tmpfile}

        store_task_result(self.request.id, result)

        return result
    except Exception as e:
        # logger.error(traceback.format_exc())
        logger.error(str(e))
        return {'error': str(e)}

@app.task(bind=True, time_limit=settings.WORKERS_MAX_TIME_LIMIT)
def export_pointcloud(self, input, **opts):
    try:
        logger.info("Exporting point cloud {} with options: {}".format(input, json.dumps(opts)))
        tmpfile = tempfile.mktemp('_pointcloud.{}'.format(opts.get('format', 'laz')), dir=settings.MEDIA_TMP)
        export_pointcloud_sync(input, tmpfile, **opts)
        result = {'file': tmpfile}

        store_task_result(self.request.id, result)

        return result
    except Exception as e:
        logger.error(str(e))
        return {'error': str(e)}

@app.task(ignore_result=True)
def check_quotas():
    profiles = Profile.objects.filter(quota__gt=-1)
    for p in profiles:
        if p.has_exceeded_quota():
            deadline = p.get_quota_deadline()
            if deadline is None:
                deadline = p.set_quota_deadline(settings.QUOTA_EXCEEDED_GRACE_PERIOD)
            now = time.time()
            if now > deadline:
                # deadline passed, delete tasks until quota is met
                logger.info("Quota deadline expired for %s, deleting tasks" % str(p.user.username))
                protected_task_ids = AirTwinImportState.objects.exclude(
                    status=AirTwinImportState.STATUS_IMPORTED
                ).values("task_id")
                deletion_candidates = Task.objects.filter(project__owner=p.user).exclude(
                    id__in=protected_task_ids
                )
                task_count = deletion_candidates.count()
                c = 0

                while p.has_exceeded_quota():
                    try:
                        last_task = deletion_candidates.order_by("-created_at").first()
                        if last_task is None:
                            logger.warning(
                                "Quota remains exceeded for %s, but all remaining tasks are protected by active AirTwin imports",
                                str(p.user.username),
                            )
                            break
                        logger.info("Deleting %s" % last_task)
                        last_task.delete()
                    except Exception as e:
                        logger.warn("Cannot delete %s for %s: %s" % (str(last_task), str(p.user.username), str(e)))
                    
                    c += 1
                    if c >= task_count:
                        break
        else:
            p.clear_quota_deadline()



