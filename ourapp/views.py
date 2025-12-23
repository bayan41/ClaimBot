import base64
from collections import defaultdict
from django.db import transaction
from django.conf import settings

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
    redirect_authenticated_user = True  # אם כבר מחובר, העבר לדאשבורד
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
    # אם המשתמש כבר מחובר, העבר לדאשבורד
    if request.user.is_authenticated:
        return redirect("dashboard")
    # אחרת, הצג את דף הבית
    return render(request, "home.html")


from django.shortcuts import redirect

def home(request):
    return redirect("login")

import os
from openai import OpenAI
from .legal_knowledge import (
    get_court_knowledge,
    get_claim_type_knowledge,
    get_system_prompt_for_document_generation,
    get_system_prompt_for_chat,
)
from .file_processor import extract_text_from_file, format_file_content_for_prompt


def ask_openai(
    message: str,
    system_message: str = None,
    conversation_history: list = None
) -> str:
    """
    שולח בקשה ל-OpenAI עם אפשרות להודעת system והיסטוריית שיחה
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return "❗ חסר OPENAI_API_KEY בשרת. הגדירי אותו ואז נסי שוב."

    client = OpenAI(api_key=api_key)
    
    messages = []
    
    # הוסף system message אם קיים
    if system_message:
        messages.append({"role": "system", "content": system_message})
    
    # הוסף היסטוריית שיחה אם קיימת
    if conversation_history:
        messages.extend(conversation_history)
    
    # הוסף ההודעה הנוכחית
    messages.append({"role": "user", "content": message})
    
    try:
        completion = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
            temperature=0.7,
        )
        return completion.choices[0].message.content or ""
    except Exception as e:
        return f"❗ שגיאה בתקשורת עם OpenAI: {str(e)}"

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
            # עבד קובץ מועלה אם קיים
            file_content = ""
            file_error = None
            file_name = ""
            if source_file:
                file_name = source_file.name
                # שמור עותק של הקובץ לפני קריאה (כי הקריאה משנה את המיקום)
                source_file.seek(0)
                extracted_text, file_error = extract_text_from_file(source_file)
                # החזר את הקובץ למיקום ההתחלה כדי שיוכל להישמר
                source_file.seek(0)
                if extracted_text:
                    file_content = format_file_content_for_prompt(extracted_text, max_length=8000)
                elif file_error:
                    # אם יש שגיאה בקריאת הקובץ, נציין זאת אבל נמשיך
                    file_content = f"\n[הערה: לא הצלחתי לקרוא את הקובץ המצורף: {file_error}]\n"
            
            # קבל מידע על בית המשפט וסוג כתב הטענות
            court_knowledge = get_court_knowledge(selected_court.name)
            claim_type_knowledge = get_claim_type_knowledge(selected_claim_type.name)
            system_prompt = get_system_prompt_for_document_generation()
            
            # בנה prompt מפורט עם כל המידע
            file_section = ""
            if file_content:
                file_section = f"""
תוכן קובץ מצורף (שם הקובץ: {file_name}):
{file_content}

השתמש במידע מהקובץ המצורף בעת יצירת כתב הטענות. אם יש מידע רלוונטי בקובץ, כלול אותו במסמך.
"""
            
            user_prompt = f"""אני צריך ליצור כתב טענות חדש. הנה כל המידע:

{court_knowledge}

{claim_type_knowledge}

פרטי התיק:
- בית משפט: {selected_court.name}
- סוג כתב הטענות: {selected_claim_type.name}
- תובע: {plaintiff_name} (ת״ז {plaintiff_id})
- נתבע: {defendant_name} (ת״ז {defendant_id})

תיאור המקרה (כפי שנמסר ע\"י עורך הדין):
{description}
{file_section}
עכשיו, כתוב טיוטת כתב טענות מלאה בעברית מקצועית לפי המידע שקיבלת:
1. השתמש בעברית משפטית מקצועית
2. חלק את המסמך לסעיפים ממוספרים
3. כלול את כל הסעיפים הנדרשים לפי סוג המסמך ובית המשפט
4. היה מדויק, עובדתי ומקצועי
5. ודא שהמסמך מתאים לבית המשפט ולסוג כתב הטענות
6. אם יש מידע רלוונטי בקובץ המצורף, השתמש בו

החזר את המסמך המלא בלבד, ללא הסברים נוספים."""

            generated_content = ask_openai(
                message=user_prompt,
                system_message=system_prompt
            )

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
    # טען active_claim רק אם יש claim parameter ב-URL
    # אם אין - נשאיר None כדי לאפשר התחלה חדשה
    claim_param = request.GET.get("claim")
    if claim_param:
        active_claim = ClaimDocument.objects.filter(pk=claim_param, user=request.user).first()
    else:
        # אם אין claim ב-URL, לא נטען active_claim (להתחלה חדשה)
        active_claim = None

    chats = (
        Chat.objects.filter(user=request.user, claim_document=active_claim).order_by("created_at")
        if active_claim
        else []
    )

    # הכן form_data מהמסמך הפעיל (אם קיים) כדי למלא את השדות
    form_data = {}
    if active_claim:
        form_data = {
            "title": active_claim.title,
            "plaintiff_name": active_claim.plaintiff_name or "",
            "plaintiff_id": active_claim.plaintiff_id or "",
            "defendant_name": active_claim.defendant_name or "",
            "defendant_id": active_claim.defendant_id or "",
            "description": active_claim.description or "",
            "court": active_claim.court.id if active_claim.court else "",
            "claim_type": active_claim.claim_type.id if active_claim.claim_type else "",
        }
        # אם יש court, ודא שהוא נבחר
        if active_claim.court:
            selected_court = active_claim.court
            ensure_default_claim_types_for_court(selected_court)
            claim_types = ClaimType.objects.filter(court=selected_court).order_by("name")
    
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
            "form_data": form_data,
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

    # קבל היסטוריית שיחה קודמת
    previous_chats = Chat.objects.filter(
        user=request.user,
        claim_document=doc
    ).order_by("created_at")
    
    # בנה היסטוריית שיחה בפורמט OpenAI
    conversation_history = []
    for chat in previous_chats:
        if chat.message:
            conversation_history.append({"role": "user", "content": chat.message})
        if chat.response:
            conversation_history.append({"role": "assistant", "content": chat.response})

    # קבל מידע על בית המשפט וסוג כתב הטענות
    court_knowledge = get_court_knowledge(doc.court.name)
    claim_type_knowledge = get_claim_type_knowledge(doc.claim_type.name)
    system_prompt = get_system_prompt_for_chat()

    # עבד קובץ מצורף אם קיים
    attachment_content = ""
    attachment_note = ""
    if attachment:
        extracted_text, file_error = extract_text_from_file(attachment)
        if extracted_text:
            attachment_content = format_file_content_for_prompt(extracted_text, max_length=5000)
            attachment_note = f"\n\nצורף קובץ בשם: {attachment.name}\nתוכן הקובץ:\n{attachment_content}\n\nהשתמש במידע מהקובץ בהתאם לבקשה."
        elif file_error:
            attachment_note = f"\n\nצורף קובץ בשם: {attachment.name}\n[הערה: לא הצלחתי לקרוא את הקובץ: {file_error}]"
        else:
            attachment_note = f"\n\nצורף קובץ בשם: {attachment.name} (התייחס אליו בהתאם לבקשה)."

    # בנה prompt מפורט
    user_prompt = f"""אני עורך דין שרוצה לתקן/לחדד טיוטת כתב טענות.

מידע על התיק:
{court_knowledge}

{claim_type_knowledge}

הטיוטה הנוכחית של כתב הטענות:
{doc.content}

בקשתי: {message}{attachment_note}

אנא:
1. הבן את בקשתי
2. עדכן את הטיוטה בהתאם לבקשה
3. שמור על עברית משפטית מקצועית
4. שמור על המבנה והפורמט של המסמך
5. ודא שהמסמך עדיין מתאים לבית המשפט ולסוג כתב הטענות

ענה בעברית כך בדיוק:
ANSWER:
[תשובה קצרה למשתמש - הסבר מה שינית]

UPDATED_DRAFT:
[הטיוטה המלאה המעודכנת - רק את המסמך עצמו, ללא הסברים נוספים]"""

    raw = ask_openai(
        message=user_prompt,
        system_message=system_prompt,
        conversation_history=conversation_history
    )
    
    answer = raw or ""
    updated_draft = ""

    if "UPDATED_DRAFT:" in answer:
        parts = answer.split("UPDATED_DRAFT:", 1)
        answer = parts[0].replace("ANSWER:", "").strip()
        updated_draft = parts[1].strip()

        if updated_draft:
            doc.content = updated_draft
            doc.save(update_fields=["content"])
    elif "ANSWER:" in answer:
        # אם יש רק תשובה ללא עדכון
        answer = answer.replace("ANSWER:", "").strip()

    Chat.objects.create(
        user=request.user,
        claim_document=doc,
        message=message if message else f"[קובץ] {attachment.name if attachment else ''}",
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
def new_claim(request: HttpRequest) -> HttpResponse:
    """דף יצירה חדש - ריק ללא נתונים קודמים"""
    ensure_israeli_courts()
    courts = Court.objects.all().order_by("name")
    selected_court_id = request.GET.get("court")
    selected_court = Court.objects.filter(id=selected_court_id).first() if selected_court_id else None
    
    claim_types = ClaimType.objects.none()
    if selected_court:
        ensure_default_claim_types_for_court(selected_court)
        claim_types = ClaimType.objects.filter(court=selected_court).order_by("name")
    
    return render(request, "new_claim.html", {
        "courts": courts,
        "selected_court": selected_court,
        "claim_types": claim_types,
    })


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
from django.http import HttpResponse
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


@login_required
def download_claim_pdf(request, claim_id):
    try:
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import cm
        from reportlab.lib.enums import TA_RIGHT
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from django.http import HttpResponse
        from django.shortcuts import get_object_or_404
        from django.conf import settings
        import io
        import os
        import html

        claim = get_object_or_404(ClaimDocument, id=claim_id, user=request.user)

        # נסה לטעון פונט עברי אם קיים
        hebrew_font_name = "Helvetica"  # ברירת מחדל
        try:
            # נסה למצוא פונט במיקומים שונים
            font_paths = [
                os.path.join(settings.BASE_DIR, "static", "fonts", "DejaVuSans.ttf"),
                os.path.join(settings.BASE_DIR, "static", "fonts", "Arial.ttf"),
                os.path.join(settings.BASE_DIR, "ClaimBot", "static", "fonts", "DejaVuSans.ttf"),
            ]
            
            font_loaded = False
            for font_path in font_paths:
                if os.path.exists(font_path):
                    try:
                        pdfmetrics.registerFont(TTFont("Hebrew", font_path))
                        hebrew_font_name = "Hebrew"
                        font_loaded = True
                        break
                    except Exception:
                        continue
            
            # אם לא מצאנו פונט, נשתמש ב-Helvetica (לא תומך עברית אבל לא יקרוס)
            if not font_loaded:
                hebrew_font_name = "Helvetica"
        except Exception:
            # אם יש שגיאה, נשתמש ב-Helvetica
            hebrew_font_name = "Helvetica"

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(
            buffer,
            pagesize=A4,
            rightMargin=2 * cm,
            leftMargin=2 * cm,
            topMargin=2 * cm,
            bottomMargin=2 * cm,
        )

        styles = getSampleStyleSheet()
        styles.add(ParagraphStyle(
            name="HebrewTitle",
            fontName=hebrew_font_name,
            fontSize=18,
            alignment=TA_RIGHT,
            spaceAfter=12,
        ))
        styles.add(ParagraphStyle(
            name="HebrewNormal",
            fontName=hebrew_font_name,
            fontSize=11,
            alignment=TA_RIGHT,
            leading=16,
            spaceAfter=6,
        ))

        story = []

        # נסה לטעון bidi אם זמין
        try:
            from bidi.algorithm import get_display
            use_bidi = True
        except ImportError:
            use_bidi = False
        
        # פונקציה להחלת RTL על טקסט בלבד (לא על HTML tags)
        def apply_rtl_to_text(text_with_html):
            """מחיל RTL על טקסט אבל שומר על HTML tags תקינים"""
            if not use_bidi:
                return '\u200F' + text_with_html  # RLM marker
            
            # נחלק את הטקסט לחלקים - HTML tags וטקסט רגיל
            import re
            parts = re.split(r'(<[^>]+>)', text_with_html)
            result = []
            for part in parts:
                if part.startswith('<') and part.endswith('>'):
                    # זה HTML tag - לא נשנה אותו
                    result.append(part)
                else:
                    # זה טקסט - נחיל RTL
                    result.append(get_display(part))
            return ''.join(result)
        
        # כותרת - RTL (ללא HTML)
        title_text = html.escape(claim.title)
        if use_bidi:
            title_rtl = get_display(title_text)
        else:
            title_rtl = '\u200F' + title_text
        story.append(Paragraph(title_rtl, styles["HebrewTitle"]))
        story.append(Spacer(1, 0.5 * cm))

        # פרטי תיק - RTL (עם HTML tags)
        details = f"""בית משפט: {html.escape(claim.court.name)}<br/>סוג כתב טענות: {html.escape(claim.claim_type.name)}<br/>"""
        if claim.plaintiff_name:
            details += f"תובע: {html.escape(claim.plaintiff_name)}"
            if claim.plaintiff_id:
                details += f" (ת״ז: {html.escape(claim.plaintiff_id)})"
            details += "<br/>"
        if claim.defendant_name:
            details += f"נתבע: {html.escape(claim.defendant_name)}"
            if claim.defendant_id:
                details += f" (ת״ז: {html.escape(claim.defendant_id)})"
            details += "<br/>"
        
        details_rtl = apply_rtl_to_text(details)
        story.append(Paragraph(details_rtl, styles["HebrewNormal"]))
        story.append(Spacer(1, 0.5 * cm))

        # תוכן המסמך - RTL (ללא HTML, רק טקסט)
        for line in claim.content.split("\n"):
            if line.strip():
                # Escape HTML אבל לא נשתמש ב-HTML tags בתוכן
                escaped_line = html.escape(line)
                if use_bidi:
                    rtl_line = get_display(escaped_line)
                else:
                    rtl_line = '\u200F' + escaped_line  # RLM marker for RTL
                story.append(Paragraph(rtl_line, styles["HebrewNormal"]))
            else:
                story.append(Spacer(1, 0.2 * cm))

        doc.build(story)
        buffer.seek(0)

        # שם הקובץ - משתמש בכותרת שהמשתמש הזין
        import re
        import urllib.parse
        
        # נקה רק תווים מסוכנים, אבל שמור עברית
        # משתמש בכותרת שהמשתמש הזין בלבד
        title = claim.title.strip()
        if not title:
            title = f"claim_{claim.id}"
        
        # נקה תווים מסוכנים אבל שמור עברית ומרווחים
        safe_filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', title)
        # החלף מרווחים בקו תחתון (אבל רק אם יש יותר ממרווח אחד)
        safe_filename = re.sub(r'\s+', '_', safe_filename)
        
        # ודא שיש שם קובץ
        if not safe_filename or safe_filename.strip() == '':
            safe_filename = f"claim_{claim.id}"
        
        filename = f"{safe_filename}.pdf"
        
        # Encode את שם הקובץ עבור Content-Disposition (תמיכה בעברית)
        encoded_filename = urllib.parse.quote(filename.encode('utf-8'))
        
        response = HttpResponse(buffer.read(), content_type="application/pdf")
        
        # שימוש ב-filename* לתמיכה מלאה ב-UTF-8
        # אם יש תווים עבריים, נשתמש רק ב-filename* (יותר אמין)
        # אם אין, נשתמש בשניהם לתאימות
        if any(ord(c) > 127 for c in safe_filename):
            # יש תווים לא-ASCII (כמו עברית) - נשתמש רק ב-filename*
            response["Content-Disposition"] = f"attachment; filename*=UTF-8''{encoded_filename}"
        else:
            # רק ASCII - נשתמש בשניהם
            response["Content-Disposition"] = f'attachment; filename="{safe_filename}.pdf"; filename*=UTF-8\'\'{encoded_filename}'
        
        return response
        
    except ImportError:
        return HttpResponse(
            "❌ חסרה ספרייה ליצירת PDF. התקן: pip install reportlab",
            content_type='text/plain; charset=utf-8'
        )
    except Exception as e:
        import traceback
        error_msg = f"❌ שגיאה ביצירת PDF: {str(e)}\n\n{traceback.format_exc()}"
        return HttpResponse(
            error_msg,
            content_type='text/plain; charset=utf-8'
        )

