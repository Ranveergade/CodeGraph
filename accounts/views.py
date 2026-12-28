from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from codegraph.rate_limit import check_rate_limit, rate_limited_response


def _safe_next_url(request):
    candidate = request.POST.get('next') or request.GET.get('next')
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return None


def register_view(request):
    if request.method == 'POST':
        allowed, retry_after = check_rate_limit(request, 'register')
        if not allowed:
            return rate_limited_response(request, retry_after)

        username = (request.POST.get('username') or '').strip()
        email = (request.POST.get('email') or '').strip()
        password = request.POST.get('password') or ''
        confirm_password = request.POST.get('confirm_password') or ''

        if not username:
            messages.error(request, 'Please enter a username.')
            return redirect('accounts:register')

        if len(username) > 150:
            messages.error(request, 'Username must be 150 characters or fewer.')
            return redirect('accounts:register')

        try:
            UnicodeUsernameValidator()(username)
        except ValidationError:
            messages.error(
                request,
                'Enter a valid username: letters, digits and @/./+/-/_ only.',
            )
            return redirect('accounts:register')

        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, 'Enter a valid email address.')
            return redirect('accounts:register')

        if not password:
            messages.error(request, 'Please enter a password.')
            return redirect('accounts:register')

        if password != confirm_password:
            messages.error(request, 'Password does not match')
            return redirect('accounts:register')

        candidate = User(username=username, email=email)
        try:
            validate_password(password, user=candidate)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            return redirect('accounts:register')

        if User.objects.filter(username=username).exists():
            messages.error(request, 'Username already exists')
            return redirect('accounts:register')

        try:
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password,
            )
        except IntegrityError:
            messages.error(request, 'Username already exists')
            return redirect('accounts:register')

        messages.success(
            request, 'Register successfully,Please login'
        )
        return redirect('accounts:login')

    return render(request, 'register.html')


def login_view(request):
    if request.user.is_authenticated:
        return redirect('analyzer:index')

    if request.method == 'POST':
        username = (request.POST.get('username') or '').strip()
        password = request.POST.get('password') or ''

        # Keyed by client IP (not username) so rotating usernames cannot bypass
        # the login brute-force limit.
        allowed, retry_after = check_rate_limit(request, 'login')
        if not allowed:
            return rate_limited_response(request, retry_after)

        if not username or not password:
            messages.error(request, 'Invalid username or password')
            return redirect('accounts:login')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)
            destination = _safe_next_url(request)
            if destination:
                return redirect(destination)
            return redirect('analyzer:index')

        messages.error(request, 'Invalid username or password')
        return redirect('accounts:login')

    return render(request, 'login.html')


@login_required
def dashboard(request):
    return redirect('analyzer:index')


def logout_view(request):
    logout(request)
    return redirect('accounts:login')
