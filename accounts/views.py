from django.shortcuts import render,redirect
from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages

# Create your views here.

def register_view(request):
    if request.method =="POST":
        username=request.POST.get("username")
        email=request.POST.get("email")
        password=request.POST.get("password")
        confirm_password=request.POST.get("confirm_password")

        if password!=confirm_password:
            messages.error(request,"Password does not match")
            return redirect("accounts:register")
        
        if User.objects.filter(username=username).exists():
            messages.error(request, "Username already exists")
            return redirect("accounts:register")
        
        user=User.objects.create_user(
            username=username,
            email=email,
            password=password
        )
        user.save()

        messages.success(request,"Register successfully,Please login")
        return redirect("accounts:login")
    return render(request, "register.html")

def login_view(request):
    if request.user.is_authenticated:
        return redirect("analyzer:index")

    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")

        user = authenticate(request, username=username, password=password)

        if user is not None:
            login(request, user)
            return redirect("analyzer:index")
        else:
            messages.error(request, "Invalid username or password")
            return redirect("accounts:login")

    return render(request, "login.html")
@login_required
def dashboard(request):
    return render(request, "dashboard.html")

def logout_view(request):
    logout(request)
    return redirect("accounts:login")