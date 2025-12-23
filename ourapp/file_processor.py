"""
מודול לעיבוד קבצים מועלים - קריאת PDF, טקסט, וקבצים אחרים
"""
import os
import mimetypes
from typing import Optional, Tuple


def extract_text_from_file(file) -> Tuple[str, Optional[str]]:
    """
    מנסה לחלץ טקסט מקובץ מועלה.
    מחזיר: (extracted_text, error_message)
    """
    if not file:
        return "", None
    
    file_name = file.name.lower()
    file_ext = os.path.splitext(file_name)[1].lower()
    
    try:
        # PDF files
        if file_ext == '.pdf':
            return extract_text_from_pdf(file)
        
        # Text files
        elif file_ext in ['.txt', '.text']:
            return extract_text_from_text_file(file)
        
        # Word documents (basic support)
        elif file_ext in ['.doc', '.docx']:
            return extract_text_from_word(file)
        
        # Try to read as text if it's a text-like file
        else:
            # Check MIME type
            file.seek(0)
            content_type = mimetypes.guess_type(file_name)[0]
            if content_type and 'text' in content_type:
                return extract_text_from_text_file(file)
            else:
                return "", f"סוג קובץ לא נתמך: {file_ext}. אנא העלה קובץ PDF, TXT, או DOC."
    
    except Exception as e:
        return "", f"שגיאה בקריאת הקובץ: {str(e)}"


def extract_text_from_pdf(file) -> Tuple[str, Optional[str]]:
    """חילוץ טקסט מקובץ PDF"""
    try:
        import PyPDF2
    except ImportError:
        try:
            import pdfplumber
        except ImportError:
            return "", "חסרה ספרייה לעיבוד PDF. התקן: pip install PyPDF2 או pip install pdfplumber"
    
    try:
        # Try PyPDF2 first
        try:
            import PyPDF2
            file.seek(0)
            pdf_reader = PyPDF2.PdfReader(file)
            text = ""
            for page in pdf_reader.pages:
                text += page.extract_text() + "\n"
            return text.strip(), None
        except:
            pass
        
        # Try pdfplumber as fallback
        try:
            import pdfplumber
            file.seek(0)
            text = ""
            with pdfplumber.open(file) as pdf:
                for page in pdf.pages:
                    page_text = page.extract_text()
                    if page_text:
                        text += page_text + "\n"
            return text.strip(), None
        except:
            pass
        
        return "", "לא הצלחתי לקרוא את קובץ ה-PDF. נסה קובץ אחר."
    
    except Exception as e:
        return "", f"שגיאה בקריאת PDF: {str(e)}"


def extract_text_from_text_file(file) -> Tuple[str, Optional[str]]:
    """קריאת קובץ טקסט"""
    try:
        file.seek(0)
        # Try UTF-8 first
        try:
            content = file.read().decode('utf-8')
            return content.strip(), None
        except UnicodeDecodeError:
            # Try Hebrew encoding (Windows-1255)
            try:
                file.seek(0)
                content = file.read().decode('windows-1255')
                return content.strip(), None
            except UnicodeDecodeError:
                # Try ISO-8859-8 (Hebrew)
                file.seek(0)
                content = file.read().decode('iso-8859-8')
                return content.strip(), None
    except Exception as e:
        return "", f"שגיאה בקריאת קובץ הטקסט: {str(e)}"


def extract_text_from_word(file) -> Tuple[str, Optional[str]]:
    """חילוץ טקסט מקובץ Word (DOC/DOCX)"""
    try:
        from docx import Document
    except ImportError:
        return "", "חסרה ספרייה לעיבוד Word. התקן: pip install python-docx"
    
    try:
        file.seek(0)
        doc = Document(file)
        text = ""
        for paragraph in doc.paragraphs:
            text += paragraph.text + "\n"
        return text.strip(), None
    except Exception as e:
        return "", f"שגיאה בקריאת קובץ Word: {str(e)}"


def format_file_content_for_prompt(file_content: str, max_length: int = 5000) -> str:
    """
    מעצב את תוכן הקובץ לשימוש ב-prompt
    חותך אם ארוך מדי
    """
    if not file_content:
        return ""
    
    if len(file_content) > max_length:
        return f"{file_content[:max_length]}...\n[הקובץ ארוך, רק החלק הראשון הוצג]"
    
    return file_content

