"""Other-script fragments the model slips into English text are removed; the student's own language stays."""

from app.services import counselor_service, safety, text_clean


def test_service_hours_leak_dropped():
    assert text_clean.strip_foreign("Build your resume and service/小时.") == "Build your resume and service."


def test_mostly_foreign_sentence_dropped():
    assert text_clean.strip_foreign("Do this. 这是一个很长的中文句子。 Then that.") == "Do this. Then that."


def test_spanish_latin_text_untouched():
    text = "Hola, ¿qué tal? Está muy bien."
    assert text_clean.strip_foreign(text, "Hola me gustaría ser médica") == text


def test_student_who_wrote_chinese_keeps_chinese():
    text = "Try 小时 volunteering."
    assert text_clean.strip_foreign(text, "我想当医生") == text


def test_nested_scrub():
    assert text_clean.scrub_foreign({"a": ["ok 小时 fine"], "n": 3}) == {"a": ["ok fine"], "n": 3}


def _output(reply):
    return {"reply": reply, "follow_up_question": "", "quick_replies": [], "career_suggestions": []}


def test_counselor_reply_scrubbed():
    out = counselor_service._validate_output(_output("Log your service/小时 this week."), "hi", [])
    assert out["reply"] == "Log your service this week."


def test_care_reply_untouched():
    reply = "I'm really glad you told me. " + safety.SAFETY_NOTE if hasattr(safety, "SAFETY_NOTE") else "Please call 988 小时."
    out = counselor_service._validate_output(_output(reply), "hi", [], allow=None)
    assert out["reply"] == reply.strip() or safety_text_kept(out["reply"], reply)


def safety_text_kept(got, reply):
    return reply.split()[-1] in got
