from django.contrib.auth import authenticate, password_validation
from django.contrib.auth.validators import UnicodeUsernameValidator
from rest_framework import serializers

from .models import ASSIGNABLE_ROLES, User


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "is_demo", "date_joined", "last_login"]
        read_only_fields = fields


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(max_length=128, trim_whitespace=False, style={"input_type": "password"})

    def validate(self, attrs):
        user = authenticate(
            request=self.context.get("request"),
            username=attrs["username"],
            password=attrs["password"],
        )
        # authenticate() returns None for inactive users too, so removed
        # accounts get the same generic message (no account enumeration).
        if user is None:
            raise serializers.ValidationError("Invalid username or password.", code="authorization")
        attrs["user"] = user
        return attrs


def _validate_new_password(password: str, user: User | None = None) -> str:
    if any(ch.isspace() for ch in password):
        raise serializers.ValidationError("Password must not contain whitespace.")
    password_validation.validate_password(password, user)
    return password


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, validators=[UnicodeUsernameValidator()])
    password = serializers.CharField(min_length=8, max_length=128, trim_whitespace=False, write_only=True)
    role = serializers.ChoiceField(choices=[r.value for r in ASSIGNABLE_ROLES])

    def validate_username(self, value: str) -> str:
        value = value.strip()
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with that username already exists.")
        return value

    def validate_password(self, value: str) -> str:
        return _validate_new_password(value)

    def create(self, validated_data):
        return User.objects.create_user(
            username=validated_data["username"],
            password=validated_data["password"],
            role=validated_data["role"],
        )


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=[r.value for r in ASSIGNABLE_ROLES], required=False)
    is_active = serializers.BooleanField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide role and/or is_active.")
        return attrs


class SetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(min_length=8, max_length=128, trim_whitespace=False, write_only=True)

    def validate_password(self, value: str) -> str:
        return _validate_new_password(value, self.context.get("target_user"))
