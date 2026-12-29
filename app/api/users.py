from django.contrib.auth.models import User
from rest_framework.views import APIView
from rest_framework import exceptions, permissions, parsers
from rest_framework.response import Response

class UsersList(APIView):
    permission_classes = (permissions.IsAuthenticated,)
    parser_classes = (parsers.JSONParser, parsers.FormParser,)

    def get(self, request):
        qs = User.objects.all()

        # Emails are private: other users need to know the whole address to find someone by email
        can_view_emails = request.user.is_staff or request.user.is_superuser

        search = self.request.query_params.get('search', None)
        if search is not None:
            by_email = qs.filter(email__istartswith=search) if can_view_emails else qs.filter(email__iexact=search).exclude(email='')
            qs = qs.filter(username__istartswith=search) | by_email
            
        limit = self.request.query_params.get('limit', None)
        if limit is not None:
            try:
                qs = qs[:abs(int(limit))]
            except ValueError:
                raise exceptions.ValidationError(detail="Invalid query parameters")

        return Response([{'username': u.username, 'email': u.email if can_view_emails or u == request.user else ''} for u in qs])