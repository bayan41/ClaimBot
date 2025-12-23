from django.urls import path
from . import views

urlpatterns = [
    # Start page
    path("", views.root, name="root"),

    # Auth
    path("login/", views.LoginView.as_view(), name="login"),
    path("logout/", views.LogoutView.as_view(), name="logout"),
    path("signup/", views.SignUpView.as_view(), name="signup"),

    # Main app
    path("dashboard/", views.dashboard, name="dashboard"),

    # Chat API (POST only; GET redirects to dashboard inside the view)
    path("chat/", views.chatPage, name="chatPage"),
    path("chat_history", views.chat_history, name="chat_history"),

    # Optional
    path("claims/new/", views.new_claim, name="new_claim"),
    path("claims/create/", views.create_claim, name="create_claim"),
    path("claims/<int:pk>/", views.view_claim, name="view_claim"),
    path("claims/<int:claim_id>/history/", views.claim_history_page, name="claim_history_page"),
    
    # Download PDF
    path("claims/<int:claim_id>/download-pdf/", views.download_claim_pdf, name="download_claim_pdf"),

]
