import hashlib

import requests
from django.contrib.auth.backends import ModelBackend
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.dispatch import receiver
from django.contrib.auth.models import User
from nodeodm.models import ProcessingNode
from app.security import get_client_ip
from webodm import settings
from guardian.shortcuts import assign_perm
import logging

logger = logging.getLogger('app.logger')

def cluster_mismatch(res):
    if settings.CLUSTER_ID is None:
        return False

    if 'cluster_id' in res:
        # Check cluster ID field
        try:
            return int(res['cluster_id']) != settings.CLUSTER_ID
        except ValueError:
            return True
    return False

def get_user_from_external_auth_response(res):
    if 'message' in res or 'error' in res:
        return None

    if 'user_id' in res and 'username' in res:
        if cluster_mismatch(res):
            return None
        
        try:
            user = User.objects.get(pk=res['user_id'])
        except User.DoesNotExist:
            user = User(pk=res['user_id'], username=res['username'])
            user.save()

        # Update user info
        if user.username != res['username']:
            user.username = res['username']
            user.save()
        
        maxQuota = -1
        if 'maxQuota' in res:
            maxQuota = res['maxQuota']
        if 'node' in res and 'limits' in res['node'] and 'maxQuota' in res['node']['limits']:
            maxQuota = res['node']['limits']['maxQuota']

        # Update quotas
        if user.profile.quota != maxQuota:
            user.profile.quota = maxQuota
            user.save()

        # Setup/update processing node
        if 'node' in res and 'hostname' in res['node'] and 'port' in res['node']:
            hostname = res['node']['hostname']
            port = res['node']['port']
            token = res['node'].get('token', '')

            # Only add/update if a token is provided, since we use 
            # tokens as unique identifiers for hostname/port updates
            if token != "":
                try:
                    node = ProcessingNode.objects.get(token=token)
                    if node.hostname != hostname or node.port != port:
                        node.hostname = hostname
                        node.port = port
                        node.save()
                    
                except ProcessingNode.DoesNotExist:
                    node = ProcessingNode(hostname=hostname, port=port, token=token)
                    node.save()
                
                if not user.has_perm('view_processingnode', node):
                    assign_perm('view_processingnode', user, node)

        return user
    else:
        return None

class ExternalBackend(ModelBackend):
    def authenticate(self, request, username=None, password=None):
        if settings.EXTERNAL_AUTH_ENDPOINT == "":
            return None
        
        try:
            r = requests.post(settings.EXTERNAL_AUTH_ENDPOINT, {
                'username': username,
                'password': password
            }, headers={'Accept': 'application/json'})
            res = r.json()

            return get_user_from_external_auth_response(res)
        except:
            return None
    
    def get_user(self, user_id):
        if settings.EXTERNAL_AUTH_ENDPOINT == "":
            return None

        try:
            return User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return None


def login_failures_key(request, username):
    value = "{}|{}".format(str(username).lower(), get_client_ip(request))
    return "login_failures_" + hashlib.sha256(value.encode('utf-8')).hexdigest()


class LoginLimitBackend:
    """
    Refuses to check passwords after too many failed attempts for a username
    from the same address. It needs to be the first backend and never
    authenticates anyone.
    """
    def authenticate(self, request, username=None, password=None):
        if cache.get(login_failures_key(request, username), 0) >= settings.LOGIN_MAX_FAILURES:
            logger.warning("Too many failed logins for {} from {}".format(username, get_client_ip(request)))
            raise PermissionDenied()
        return None

    def get_user(self, user_id):
        return None


@receiver(user_login_failed, dispatch_uid="login_limit_on_failed")
def count_login_failure(sender, credentials, request=None, **kwargs):
    if credentials.get('username') is None:
        return

    key = login_failures_key(request, credentials['username'])

    # Attempts made while blocked do not count, or users would remain locked out
    if not cache.add(key, 1, settings.LOGIN_LOCKOUT_SECONDS) and cache.get(key, 0) < settings.LOGIN_MAX_FAILURES:
        try:
            cache.incr(key)
        except ValueError:
            # Just expired
            pass


@receiver(user_logged_in, dispatch_uid="login_limit_on_logged_in")
def clear_login_failures(sender, request, user, **kwargs):
    cache.delete(login_failures_key(request, user.username))
