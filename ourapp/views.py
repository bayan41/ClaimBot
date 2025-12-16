import base64
from collections import defaultdict
from django.db import transaction

from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View

from openai import OpenAI

from .models import (
    Chat,
    Court,
    ClaimType,
    ClaimParameter,
    ClaimDocument,
    ClaimParameterValue,
)
from .forms import LawyerSignUpForm


class LoginView(auth_views.LoginView):
    template_name = "login.html"
    redirect_authenticated_user = False
    from .forms import LoginForm as _LoginForm
    form_class = _LoginForm

    # אחרי Login תמיד לדאשבורד המאוחד
    def get_success_url(self):
        return "/dashboard/"


class LogoutView(auth_views.LogoutView):
    next_page = "login"



class SignUpView(View):
    template_name = "signup.html"

    def get(self, request: HttpRequest) -> HttpResponse:
        if request.user.is_authenticated:
            return redirect("dashboard")
        form = LawyerSignUpForm()
        return render(request, self.template_name, {"form": form})

    def post(self, request: HttpRequest) -> HttpResponse:
        form = LawyerSignUpForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("login")
        return render(request, self.template_name, {"form": form})


def encode_image(image_file):
    return base64.b64encode(image_file.read()).decode("utf-8")

def root(request):
    return redirect("login")


from django.shortcuts import redirect

def home(request):
    return redirect("login")

import os
from openai import OpenAI



def ask_openai(message: str) -> str:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "❗ חסר OPENAI_API_KEY בשרת. הגדירי אותו ואז נסי שוב."

    client = OpenAI(api_key=api_key)
    completion = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": message}],
    )
    return completion.choices[0].message.content or ""

ISRAELI_COURTS = [
    "בית משפט לתביעות קטנות",
    "בית משפט שלום",
    "בית משפט מחוזי",
    "בית משפט לתעבורה",
    "בית הדין לעבודה",
]
def ensure_israeli_courts():
    for name in ISRAELI_COURTS:
        Court.objects.get_or_create(name=name)


ISRAELI_CLAIM_TYPES = [
    "כתב תביעה",
    "כתב הגנה",
    "בקשה",
    "תגובה לבקשה",
    "סיכומים",
]

def ensure_default_claim_types_for_court(court):
    # אם אין סוגים לבית משפט הזה — נייצר ברירת מחדל
    if not ClaimType.objects.filter(court=court).exists():
        for name in ISRAELI_CLAIM_TYPES:
            ClaimType.objects.get_or_create(court=court, name=name)

def _resolve_court(value: str, other_text: str = ""):
    """
    מקבל ערך מ-HTML:
    - "" => None
    - "other" => משתמשים ב-other_text
    - אחרת => זה שם בעברית (מהרשימה) => נשמור/נשלוף מה-DB לפי name
    """
    value = (value or "").strip()
    other_text = (other_text or "").strip()

    if not value:
        return None, "יש לבחור בית משפט."

    if value == "other":
        if not other_text:
            return None, "יש להזין שם בית משפט (אחר)."
        court, _ = Court.objects.get_or_create(name=other_text)
        return court, None

    # value הוא שם בית משפט בעברית מהרשימה
    court, _ = Court.objects.get_or_create(name=value)
    return court, None


def _resolve_claim_type(court, value: str, other_text: str = ""):
    """
    מקבל ערך מ-HTML:
    - "" => None
    - "other" => משתמשים ב-other_text
    - אחרת => זה שם בעברית מהרשימה => נשמור/נשלוף מה-DB לפי (court, name)
    """
    value = (value or "").strip()
    other_text = (other_text or "").strip()

    if not value:
        return None, "יש לבחור סוג כתב טענות."

    if value == "other":
        if not other_text:
            return None, "יש להזין סוג כתב טענות (אחר)."
        ct, created = ClaimType.objects.get_or_create(court=court, name=other_text)
        return ct, None

    # value הוא שם סוג כתב מהרשימה
    ct, created = ClaimType.objects.get_or_create(court=court, name=value)
   

    return ct, None
import re
from collections import defaultdict
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpRequest, HttpResponse
from django.shortcuts import redirect, render

from .models import Chat, Court, ClaimType, ClaimDocument

def _is_valid_id_9_digits(value: str) -> bool:
    return bool(re.fullmatch(r"\d{9}", (value or "").strip()))

@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    ensure_israeli_courts()

    user_documents = (
        ClaimDocument.objects.filter(user=request.user)
        .select_related("court", "claim_type")
        .order_by("-created_at")
    )

    courts = Court.objects.order_by("name")
    selected_court = None
    claim_types = ClaimType.objects.none()
    selected_claim_type = None
    active_claim = None
    error = None

    # ---------- GET: בחירת בית משפט כדי לטעון סוגי כתב ----------
    court_id = request.GET.get("court")
    if court_id:
        selected_court = Court.objects.filter(id=court_id).first()
        if selected_court:
            ensure_default_claim_types_for_court(selected_court)
            claim_types = ClaimType.objects.filter(court=selected_court).order_by("name")

    # ---------- POST: יצירה עם AI ----------
    if request.method == "POST" and request.POST.get("action") == "generate":
        court_id = request.POST.get("court")
        claim_type_value = request.POST.get("claim_type")  # id או "other"
        claim_type_other = (request.POST.get("claim_type_other") or "").strip()

        title = (request.POST.get("title") or "").strip()
        description = (request.POST.get("description") or "").strip()
        source_file = request.FILES.get("source_file")

        plaintiff_name = (request.POST.get("plaintiff_name") or "").strip()
        plaintiff_id = (request.POST.get("plaintiff_id") or "").strip()
        defendant_name = (request.POST.get("defendant_name") or "").strip()
        defendant_id = (request.POST.get("defendant_id") or "").strip()

        selected_court = Court.objects.filter(id=court_id).first()
        if selected_court:
            ensure_default_claim_types_for_court(selected_court)
            claim_types = ClaimType.objects.filter(court=selected_court).order_by("name")

        # resolve claim type (כולל other)
        selected_claim_type = None
        if selected_court:
            if claim_type_value == "other":
                if not claim_type_other:
                    error = "בחרת 'אחר' – יש להקליד סוג כתב טענות."
                else:
                    selected_claim_type, _ = ClaimType.objects.get_or_create(
                        court=selected_court, name=claim_type_other
                    )
            else:
                selected_claim_type = ClaimType.objects.filter(id=claim_type_value).first()

        # validations
        if not error:
            if not selected_court:
                error = "יש לבחור בית משפט."
            elif not selected_claim_type:
                error = "יש לבחור סוג כתב טענות."
            elif not title:
                error = "יש למלא כותרת."
            elif not plaintiff_name or not plaintiff_id or not defendant_name or not defendant_id:
                error = "יש למלא שם ות״ז לתובע ולנתבע."
            elif not _is_valid_id_9_digits(plaintiff_id) or not _is_valid_id_9_digits(defendant_id):
                error = "ת״ז חייבת להיות בדיוק 9 ספרות (מספרים בלבד)."
            elif not description:
                error = "יש למלא תיאור."

        if not error:
            prompt = (
                "אתה ClaimBot, עוזר משפטי בישראל שמנסח טיוטות כתבי טענות בעברית מקצועית.\n"
                f"בית משפט: {selected_court.name}\n"
                f"סוג כתב הטענות: {selected_claim_type.name}\n"
                f"תובע: {plaintiff_name} (ת״ז {plaintiff_id})\n"
                f"נתבע: {defendant_name} (ת״ז {defendant_id})\n\n"
                "תיאור המקרה (כפי שנמסר ע\"י עורך הדין):\n"
                f"{description}\n\n"
                "כתוב טיוטת כתב טענות מלאה בעברית, מחולקת לסעיפים ממוספרים, כולל רקע עובדתי, טענות וסיכום."
            )

            generated_content = ask_openai(prompt)

            active_claim = ClaimDocument.objects.create(
                user=request.user,
                court=selected_court,
                claim_type=selected_claim_type,
                title=title,
                plaintiff_name=plaintiff_name,
                plaintiff_id=plaintiff_id,
                defendant_name=defendant_name,
                defendant_id=defendant_id,
                description=description,
                source_file=source_file,
                content=generated_content,
            )

            # ✅ נשארים בדאשבורד ומציגים את המסמך החדש
            return redirect(f"/dashboard/?claim={active_claim.id}")

    # ---------- active_claim ----------
    claim_param = request.GET.get("claim")
    if claim_param:
        active_claim = ClaimDocument.objects.filter(pk=claim_param, user=request.user).first()
    if active_claim is None:
        active_claim = user_documents.first() if user_documents.exists() else None

    chats = (
        Chat.objects.filter(user=request.user, claim_document=active_claim).order_by("created_at")
        if active_claim
        else []
    )

    return render(
        request,
        "dashboard.html",
        {
            "documents": user_documents,
            "courts": courts,
            "claim_types": claim_types,
            "selected_court": selected_court,
            "selected_claim_type": selected_claim_type,
            "error": error,
            "active_claim": active_claim,
            "chats": chats,
        },
    )

@login_required
def chatPage(request: HttpRequest) -> HttpResponse:
    if request.method == "GET":
        return redirect("dashboard")

    message = (request.POST.get("message") or "").strip()
    claim_id = (request.POST.get("claim_id") or "").strip()
    attachment = request.FILES.get("file")

    if not message and not attachment:
        return JsonResponse({"message": "", "response": "", "updated_draft": ""})

    doc = ClaimDocument.objects.filter(pk=claim_id, user=request.user).first()
    if not doc:
        return JsonResponse({"message": message, "response": "אין טיוטה פעילה.", "updated_draft": ""})

    attachment_note = ""
    if attachment:
        attachment_note = f"\n\nצורף קובץ בשם: {attachment.name} (התייחס אליו בהתאם לבקשה)."

    prompt = (
        "אתה ClaimBot, עוזר משפטי בישראל. המשתמש רוצה לתקן/לחדד טיוטת כתב טענות.\n\n"
        "הטיוטה הנוכחית:\n"
        f"{doc.content}\n\n"
        f"בקשת המשתמש: {message}{attachment_note}\n\n"
        "ענה בעברית כך בדיוק:\n"
        "ANSWER:\n"
        "- תשובה קצרה למשתמש\n\n"
        "UPDATED_DRAFT:\n"
        "- החזר את הטיוטה המלאה אחרי התיקון\n"
    )

    raw = ask_openai(prompt)
    answer = raw or ""
    updated_draft = ""

    if "UPDATED_DRAFT:" in answer:
        parts = answer.split("UPDATED_DRAFT:", 1)
        answer = parts[0].replace("ANSWER:", "").strip()
        updated_draft = parts[1].strip()

        if updated_draft:
            doc.content = updated_draft
            doc.save(update_fields=["content"])

    Chat.objects.create(
        user=request.user,
        claim_document=doc,
        message=message if message else f"[קובץ] {attachment.name}",
        response=answer,
        attachment=attachment,
    )

    return JsonResponse({"message": message, "response": answer, "updated_draft": updated_draft})

@login_required
def chat_history(request: HttpRequest) -> JsonResponse:
    claim_id = request.GET.get("claim_id")
    qs = Chat.objects.filter(user=request.user).order_by("created_at")
    if claim_id:
        qs = qs.filter(claim_document_id=claim_id)

    grouped = defaultdict(list)
    for chat in qs:
        date = chat.created_at.strftime("%Y-%m-%d")
        grouped[date].append({
            "id": chat.id,
            "message": chat.message,
            "response": chat.response,
            "created_at": chat.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        })

    return JsonResponse({"grouped_chats": sorted(grouped.items(), reverse=True)})


@login_required
def create_claim(request: HttpRequest) -> HttpResponse:
    courts = Court.objects.all().order_by("name")
    selected_court_id = request.GET.get("court") or request.POST.get("court")
    selected_claim_type_id = request.GET.get("claim_type") or request.POST.get(
        "claim_type"
    )

    selected_court = Court.objects.filter(id=selected_court_id).first()
    claim_types = (
        ClaimType.objects.filter(court=selected_court).order_by("name")
        if selected_court
        else ClaimType.objects.none()
    )

    selected_claim_type = (
        ClaimType.objects.filter(id=selected_claim_type_id).first()
        if selected_claim_type_id
        else None
    )

    parameters = (
        ClaimParameter.objects.filter(claim_type=selected_claim_type)
        if selected_claim_type
        else []
    )

    if request.method == "POST" and selected_claim_type:
        title = request.POST.get("title") or f"{selected_claim_type.name} - Draft"

        # Build prompt for ClaimBot using parameters
        param_values = []
        for param in parameters:
            value = request.POST.get(f"param_{param.id}", "").strip()
            if param.required and not value:
                # Simple validation error – re-render page with message
                return render(
                    request,
                    "create_claim.html",
                    {
                        "courts": courts,
                        "claim_types": claim_types,
                        "selected_court": selected_court,
                        "selected_claim_type": selected_claim_type,
                        "parameters": parameters,
                        "error": f"Please fill the field: {param.label}",
                    },
                )
            param_values.append((param, value))

        prompt_lines = [
            "You are ClaimBot, a legal assistant drafting pleadings in clear professional English.",
            f"Court: {selected_court.name if selected_court else ''}",
            f"Pleading type: {selected_claim_type.name}",
            "",
            "Below are the case details and parameters provided by the lawyer:",
        ]

        for param, value in param_values:
            prompt_lines.append(f"{param.label}: {value}")

        prompt_lines.append(
            "\nBased on the data, draft a full pleading in English, numbered sections, "
            "including facts, causes of action/defence, and a concluding summary."
        )

        prompt = "\n".join(prompt_lines)
        generated_content = ask_openai(prompt)

        claim_doc = ClaimDocument.objects.create(
            user=request.user,
            court=selected_court,
            claim_type=selected_claim_type,
            title=title,
            content=generated_content,
        )

        for param, value in param_values:
            ClaimParameterValue.objects.create(
                claim_document=claim_doc,
                parameter=param,
                value=value,
            )

        return redirect("view_claim", pk=claim_doc.pk)

    return render(
        request,
        "create_claim.html",
        {
            "courts": courts,
            "claim_types": claim_types,
            "selected_court": selected_court,
            "selected_claim_type": selected_claim_type,
            "parameters": parameters,
        },
    )


@login_required
def view_claim(request: HttpRequest, pk: int) -> HttpResponse:
    claim_doc = get_object_or_404(
        ClaimDocument.objects.select_related("court", "claim_type"),
        pk=pk,
        user=request.user,
    )
    parameter_values = (
        ClaimParameterValue.objects.filter(claim_document=claim_doc)
        .select_related("parameter")
        .order_by("parameter__order")
    )
    return render(
        request,
        "view_claim.html",
        {"document": claim_doc, "parameter_values": parameter_values},
    )

from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from .models import ClaimDocument, Chat

from django.contrib.auth.decorators import login_required
from django.shortcuts import render, get_object_or_404
from .models import ClaimDocument, Chat


@login_required
def claim_history_page(request, claim_id):
    claim = get_object_or_404(ClaimDocument, id=claim_id, user=request.user)

    chats = (
        Chat.objects
        .filter(user=request.user, claim_document=claim)
        .order_by("created_at")
    )

    return render(request, "claim_history.html", {
        "claim": claim,
        "chats": chats,
    })
