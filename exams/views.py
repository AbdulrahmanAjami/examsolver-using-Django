import os
from django.shortcuts import render, redirect
from django.contrib import messages
from dotenv import load_dotenv
from google import genai
from google.genai import types
import pdfplumber
import json
import re
import time

load_dotenv()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")


def call_gemini_with_retry(client, model, contents, config, max_retries=3):
    """
    استدعاء Gemini API مع إعادة المحاولة في حالة تجاوز الحد
    """
    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model,
                contents=contents,
                config=config
            )
            return response, None
        except Exception as e:
            error_msg = str(e)
            
            # التحقق من خطأ تجاوز الحد
            if "429" in error_msg or "RESOURCE_EXHAUSTED" in error_msg:
                if attempt < max_retries - 1:
                    # استخراج وقت الانتظار من الرسالة
                    wait_time = 60  # افتراضي
                    retry_match = re.search(r'retry in (\d+)', error_msg.lower())
                    if retry_match:
                        wait_time = int(float(retry_match.group(1))) + 5
                    
                    print(f"تم تجاوز الحد. الانتظار {wait_time} ثانية...")
                    time.sleep(wait_time)
                    continue
                else:
                    return None, "تم تجاوز حد الاستخدام. الرجاء المحاولة بعد دقيقة."
            else:
                return None, f"خطأ في API: {error_msg}"
    
    return None, "فشلت جميع محاولات الاتصال"


def clean_json_text(text):
    """
    تنظيف نص JSON الناتج من Gemini لضمان json.loads صالح
    """
    # إزالة code blocks إذا كانت موجودة
    text = re.sub(r'^```json\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'^```\s*', '', text, flags=re.MULTILINE)
    text = text.strip()
    
    # استبدال الاقتباسات الذكية
    text = text.replace(""", '"').replace(""", '"')
    text = text.replace("'", "'").replace("'", "'")
    
    # استبدال الشرطات الطويلة
    text = text.replace("–", "-").replace("—", "-")
    
    # التأكد من أن النص يبدأ وينتهي بأقواس JSON
    if not text.startswith('[') and not text.startswith('{'):
        # محاولة إيجاد بداية JSON
        json_start = text.find('[')
        if json_start == -1:
            json_start = text.find('{')
        if json_start != -1:
            text = text[json_start:]
    
    if text.startswith('[') and not text.endswith(']'):
        # محاولة إيجاد نهاية JSON
        json_end = text.rfind(']')
        if json_end != -1:
            text = text[:json_end + 1]
        else:
            text = text + ']'
    elif text.startswith('{') and not text.endswith('}'):
        json_end = text.rfind('}')
        if json_end != -1:
            text = text[:json_end + 1]
        else:
            text = text + '}'
    
    return text


def exam_start(request):
    if request.method == "POST" and request.FILES.get("pdf"):
        pdf_file = request.FILES['pdf']

        temp_path = f"temp_{pdf_file.name}"
        with open(temp_path, "wb+") as f:
            for chunk in pdf_file.chunks():
                f.write(chunk)

        pdf_text = ""
        with pdfplumber.open(temp_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    # دمج الأسطر وإزالة الفراغات الكبيرة
                    page_text = ' '.join(line.strip() for line in page_text.splitlines() if line.strip())
                    pdf_text += page_text + "\n"

        os.remove(temp_path)

        client = genai.Client(api_key=GEMINI_API_KEY)
        prompt = f"""
استخرج كل سؤال من نص الامتحان التالي مع خيارات الإجابة وأرجع النتيجة بصيغة JSON فقط.

نص الامتحان:
{pdf_text}

يجب أن يكون الرد عبارة عن مصفوفة JSON فقط بهذا الشكل بالضبط:
[
    {{
        "id": 1,
        "text": "نص السؤال الأول",
        "type": "mcq",
        "options": [
            {{"key": "A", "value": "الخيار الأول"}},
            {{"key": "B", "value": "الخيار الثاني"}},
            {{"key": "C", "value": "الخيار الثالث"}},
            {{"key": "D", "value": "الخيار الرابع"}}
        ]
    }},
    {{
        "id": 2,
        "text": "نص السؤال الثاني",
        "type": "mcq",
        "options": [
            {{"key": "A", "value": "الخيار الأول"}},
            {{"key": "B", "value": "الخيار الثاني"}},
            {{"key": "C", "value": "الخيار الثالث"}},
            {{"key": "D", "value": "الخيار الرابع"}}
        ]
    }}
]

ملاحظات مهمة:
- استخرج جميع الخيارات المتاحة لكل سؤال (A, B, C, D أو أكثر)
- إذا لم تكن هناك خيارات واضحة في السؤال، اجعل type: "text" بدون options
- لا تضف أي نص قبل أو بعد JSON
- لا تستخدم ```json أو أي code blocks
- استخدم اقتباسات مزدوجة عادية فقط
- تأكد من أن JSON صالح تماماً
"""
        
        contents = [types.Part(text=prompt)]
        
        try:
            response, error = call_gemini_with_retry(
                client=client,
                model="gemini-2.5-flash",
                contents=contents,
                config=types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=8000,
                )
            )
            
            if error:
                print(f"=== خطأ: {error} ===")
                questions = [{"id": 1, "text": f"خطأ: {error}", "type": "text"}]
                request.session['questions'] = questions
                return redirect('exam_take')
            
            clean_text = clean_json_text(response.text)
            questions = json.loads(clean_text)
            
            # التحقق من أن النتيجة قائمة
            if not isinstance(questions, list):
                raise ValueError("الاستجابة ليست قائمة")
            
            # التأكد من وجود أسئلة
            if len(questions) == 0:
                raise ValueError("لم يتم استخراج أي أسئلة")
            
            print("=== تم استخراج الأسئلة بنجاح ===")
            print(f"عدد الأسئلة: {len(questions)}")
            
        except json.JSONDecodeError as e:
            print("=== خطأ في تحليل JSON ===")
            print(f"النص الأصلي: {response.text[:500]}")
            print(f"النص المنظف: {clean_text[:500]}")
            print(f"الخطأ: {str(e)}")
            questions = [{"id": 1, "text": "خطأ في استخراج الأسئلة من PDF. الرجاء المحاولة مرة أخرى.", "type": "text"}]
        except Exception as e:
            print(f"=== خطأ عام: {str(e)} ===")
            questions = [{"id": 1, "text": f"حدث خطأ: {str(e)}", "type": "text"}]

        request.session['questions'] = questions
        return redirect('exam_take')

    return render(request, "index.html")


def exam_take(request):
    questions = request.session.get('questions')
    if not questions:
        return redirect('exam_start')
    return render(request, "exam.html", {"questions": questions})


def exam_submit(request):
    questions = request.session.get('questions')
    if not questions:
        return redirect('exam_start')

    if request.method == "POST":
        user_answers = {}
        for q in questions:
            ans = request.POST.get(f"q{q['id']}", "").strip()
            user_answers[q['id']] = ans

        client = genai.Client(api_key=GEMINI_API_KEY)
        results = []

        for q in questions:
            user_ans = user_answers.get(q['id'], "")
            
            # تخطي الأسئلة الفارغة
            if not user_ans:
                results.append({
                    "id": q['id'],
                    "question": q['text'],
                    "user_answer": "لم يتم الإجابة",
                    "correct_answer": "غير متاح",
                    "is_correct": False,
                    "explanation": "لم تقم بالإجابة على هذا السؤال"
                })
                continue
            
            prompt = f"""
قم بتقييم إجابة الطالب التالية وأرجع النتيجة بصيغة JSON فقط.

السؤال: {q['text']}
الخيارات المتاحة: {json.dumps(q.get('options', []), ensure_ascii=False)}
إجابة الطالب: {user_ans}

يجب أن يكون الرد بصيغة JSON بهذا الشكل بالضبط:
{{
    "id": {q['id']},
    "user_answer": "{user_ans}",
    "correct_answer": "الإجابة الصحيحة (مثلاً: A أو B)",
    "correct_answer_text": "نص الإجابة الصحيحة الكامل",
    "is_correct": true,
    "explanation": "شرح مفصل لماذا هذه الإجابة صحيحة أو خاطئة"
}}

ملاحظات:
- استخدم true أو false لحقل is_correct (بدون اقتباسات)
- قارن إجابة الطالب مع الخيارات المتاحة
- لا تضف أي نص قبل أو بعد JSON
- تأكد من أن JSON صالح
"""
            
            try:
                contents = [types.Part(text=prompt)]
                response, error = call_gemini_with_retry(
                    client=client,
                    model="gemini-2.5-flash",
                    contents=contents,
                    config=types.GenerateContentConfig(
                        temperature=0.2,
                        max_output_tokens=2000,
                    )
                )
                
                if error:
                    raise Exception(error)

                clean_text = clean_json_text(response.text)
                res = json.loads(clean_text)
                
                # إضافة السؤال للنتيجة
                res['question'] = q['text']
                
            except Exception as e:
                print(f"خطأ في تقييم السؤال {q['id']}: {str(e)}")
                res = {
                    "id": q['id'],
                    "question": q['text'],
                    "options": q.get('options', []),
                    "user_answer": user_ans,
                    "correct_answer": "غير متاح",
                    "correct_answer_text": "غير متاح",
                    "is_correct": False,
                    "explanation": f"حدث خطأ أثناء تقييم الإجابة: {str(e)}"
                }

            results.append(res)

        # حساب الدرجة الإجمالية
        total_questions = len(results)
        correct_answers = sum(1 for r in results if r.get('is_correct', False))
        score_percentage = (correct_answers / total_questions * 100) if total_questions > 0 else 0
        
        request.session['results'] = results
        request.session['score'] = {
            'total': total_questions,
            'correct': correct_answers,
            'percentage': round(score_percentage, 2)
        }

        return render(request, "results.html", {
            "results": results,
            "score": request.session['score']
        })

    return redirect('exam_take')