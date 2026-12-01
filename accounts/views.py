from django.contrib.auth.models import update_last_login
from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .models import Role, User
from .permissions import IsAdmin
from .serializers import (
    LoginSerializer,
    SetPasswordSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"

    def post(self, request):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        update_last_login(None, user)
        return Response({"token": token.key, "user": UserSerializer(user).data})


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class UserViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """Admin-only user management.

    Admins can create auditors/technicians, change their role, reset their
    password, deactivate (revoke access) or delete them. Admin accounts, demo
    accounts and the caller's own account are read-only here.
    """

    permission_classes = [IsAdmin]
    serializer_class = UserSerializer
    queryset = User.objects.order_by("username")

    def _ensure_manageable(self, target: User) -> None:
        if target.pk == self.request.user.pk:
            raise PermissionDenied("You cannot change your own account here.")
        if target.role == Role.ADMIN:
            raise PermissionDenied("Admin accounts cannot be changed through the API.")
        if target.is_demo:
            raise PermissionDenied("Demo accounts are managed by the seed command and cannot be changed.")

    def create(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        target = self.get_object()
        self._ensure_manageable(target)
        serializer = UserUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            for field, value in serializer.validated_data.items():
                setattr(target, field, value)
            target.save()
            if not target.is_active:
                Token.objects.filter(user=target).delete()
        return Response(UserSerializer(target).data)

    @action(detail=True, methods=["post"], url_path="set-password")
    def set_password(self, request, pk=None):
        target = self.get_object()
        self._ensure_manageable(target)
        serializer = SetPasswordSerializer(data=request.data, context={"target_user": target})
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            target.set_password(serializer.validated_data["password"])
            target.save(update_fields=["password"])
            # Force re-login everywhere with the new password.
            Token.objects.filter(user=target).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def perform_destroy(self, instance):
        self._ensure_manageable(instance)
        # Movement history keeps a username snapshot, so deleting is safe.
        instance.delete()
