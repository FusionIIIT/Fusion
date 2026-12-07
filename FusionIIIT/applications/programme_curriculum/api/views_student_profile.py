"""
Student first-login profile-completion popup: GET the logged-in student's
record (frozen + prefilled editable fields) and POST the completed profile.
Data lives on StudentBatchUpload / PhdStudentBatchUpload (linked to the user
via create_user_account).
"""
import json
import re
from datetime import date

from django.db import transaction

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from applications.academic_information.models import Student
from applications.globals.access import _user_from_request
from applications.programme_curriculum.models_student_management import (
    StudentBatchUpload,
    PhdStudentBatchUpload,
    StudentProfileRequest,
)
from .views_student_management import (
    _decode_base64_blob, _student_image_url, _safe_decimal_conversion,
)
from .account_sync import (
    _clean, _digits, reservation_category, sync_account_from_admission,
)
from .profile_request import (
    STUDENT_AGE_RANGE, account_details, plausible_birth_date, programme_group, request_for_user,
)


# What a student may change on their own record. The rest comes from the
# admission file and only the academic section can correct it.
ALWAYS_EDITABLE = (
    "phone_number", "apaar_id", "father_occupation", "mother_occupation",
    "parent_email", "income_group", "income", "state", "resume_link",
)

# Left blank at admission, so the student may fill it in once and no more.
FILL_ONCE = (
    "aadhar_number", "hindi_name", "minority", "blood_group",
    "blood_group_remarks", "nationality", "country", "address",
    "father_mobile", "mother_mobile",
)

IMAGE_MAX_KB = {"photo": 200, "signature": 30}

# Only PG and PhD students are paid a stipend, so only they are asked for
# an account.
BANK_FIELDS = ("bank_name", "bank_account_no", "ifsc_code")


def _wants_bank_details(rec, req=None):
    """PG and PhD students are paid a stipend, so they must give an account."""
    if req is not None and programme_group(req.student) in ("PG", "PHD"):
        return True
    if rec is not None:
        if isinstance(rec, PhdStudentBatchUpload):
            return True
        return (getattr(rec, "programme_type", "") or "").lower() in ("pg", "phd")
    return False


def _editable_fields(rec, req=None):
    # A student asked to (re)submit changes their details only through the
    # popup form, which counts each submission; only the resume link is free.
    if req is not None:
        return ["resume_link"]
    filled = [f for f in FILL_ONCE if str(getattr(rec, f, "") or "").strip()]
    fields = list(ALWAYS_EDITABLE) + [f for f in FILL_ONCE if f not in filled]
    if _wants_bank_details(rec):
        fields += list(BANK_FIELDS)
    return fields


def _get_student_record(user):
    """(admission record or None, profile update request or None)."""
    if user is None:
        return None, None
    rec = (
        StudentBatchUpload.objects.filter(user=user).first()
        or PhdStudentBatchUpload.objects.filter(user=user).first()
    )
    return rec, request_for_user(user)


NO_CHANCES_LEFT = "No chances left; contact the academic office"
ALREADY_SUBMITTED = "Your details were already submitted. Reload the page to see them."
REQUEST_CATEGORIES = ("GEN", "OBC", "SC", "ST", "EWS")
INVALID_BIRTH_DATE = "Enter a valid date of birth (age {} to {})".format(*STUDENT_AGE_RANGE)


def _request_category_and_dob(text, errors):
    """The category and date of birth a request student confirms in the form,
    checked; errors go into `errors`."""
    category = str(text("category")).upper()
    if not category:
        errors["category"] = "Category is required"
    elif category not in REQUEST_CATEGORIES:
        errors["category"] = "Category must be GEN, OBC, SC, ST or EWS"
    dob = None
    raw = str(text("date_of_birth"))
    if not raw:
        errors["date_of_birth"] = "Date of birth is required"
    else:
        try:
            dob = date.fromisoformat(raw)
        except ValueError:
            dob = None
        if not plausible_birth_date(dob):
            errors["date_of_birth"] = INVALID_BIRTH_DATE
            dob = None
    return category, dob


# As the admission upload screen offers them, which is what the records hold
# (the model's own choices list differs and is not used).
PWD_CATEGORIES = (
    "Locomotor Disability", "Low vision Disability", "Deaf Disability",
    "Cerebral Palsy", "Dyslexia", "Amputee (Both Hand)", "Deafness",
    "Any other (remarks)",
)
PWD_OTHER = "Any other (remarks)"


def _request_pwd(text, errors):
    """Whether a request student has a disability, and which, checked; the
    category and remarks are dropped for No. Errors go into `errors`."""
    pwd = str(text("pwd")).upper()
    category = str(text("pwd_category"))
    remarks = str(text("pwd_category_remarks"))
    if not pwd:
        errors["pwd"] = "PWD is required"
    elif pwd not in ("YES", "NO"):
        errors["pwd"] = "PWD must be Yes or No"
    if pwd != "YES":
        return pwd, None, None
    if not category:
        errors["pwd_category"] = "PWD category is required"
    elif category not in PWD_CATEGORIES:
        errors["pwd_category"] = "Choose a PWD category from the list"
    elif category == PWD_OTHER and not remarks:
        errors["pwd_category_remarks"] = "Please describe the disability"
    return pwd, category, (remarks if category == PWD_OTHER else None)


def _serialize(rec, req=None):
    holder = rec if rec is not None else req
    if rec is not None:
        is_phd = isinstance(rec, PhdStudentBatchUpload)
        programme_type = "phd" if is_phd else getattr(rec, "programme_type", "")
        frozen = {
            "roll_number": rec.roll_number or "",
            "name": rec.name or "",
            "discipline": (rec.discipline if is_phd else rec.branch) or "",
            "specialization": "" if is_phd else (getattr(rec, "specialization", "") or ""),
            "gender": rec.gender or "",
            "category": rec.category or "",
            "father_name": rec.father_name or "",
            "mother_name": rec.mother_name or "",
            "date_of_birth": rec.date_of_birth.isoformat() if rec.date_of_birth else "",
            "pwd": rec.pwd or "NO",
            "admission_mode": (
                getattr(rec, "admission_type", "") if is_phd else getattr(rec, "admission_mode", "")
            )
            or "",
        }
        fallback = {}
        if req is not None:
            # the account has the office's corrections, so a request student
            # sees it: name, gender and parents read-only, category and date
            # of birth to confirm (the record's date when the account's is a
            # default or impossible one)
            account = account_details(req)
            for field in ("name", "gender", "father_name", "mother_name", "category", "pwd"):
                frozen[field] = account[field] or frozen[field]
            frozen["date_of_birth"] = account["date_of_birth"] or (
                rec.date_of_birth.isoformat()
                if plausible_birth_date(rec.date_of_birth) else "")
    else:
        # The batches before Upcoming Batches: read-only details from the account.
        frozen = account_details(req)
        fallback = {"phone_number": frozen.pop("account_phone"),
                    "address": frozen.pop("account_address")}
        group = programme_group(req.student)
        is_phd = group == "PHD"
        programme_type = {"PHD": "phd", "PG": "pg"}.get(group, "ug")

    def value(field):
        return getattr(holder, field, None) or fallback.get(field, "") or ""

    data = {
        "profile_completed": (req.submissions > 0) if req is not None else rec.profile_completed,
        "is_phd": is_phd,
        "programme_type": programme_type,
        # Frozen (read-only) fields
        **frozen,
        # Editable fields (prefilled from DB)
        "pwd_category": value("pwd_category"),
        "pwd_category_remarks": value("pwd_category_remarks"),
        "aadhar_number": value("aadhar_number"),
        "apaar_id": value("apaar_id"),
        "hindi_name": value("hindi_name"),
        "photo": _student_image_url(holder, "photo"),
        "signature": _student_image_url(holder, "signature"),
        "minority": value("minority"),
        "phone_number": value("phone_number"),
        "parent_email": value("parent_email"),
        "father_occupation": value("father_occupation"),
        "mother_occupation": value("mother_occupation"),
        "father_mobile": value("father_mobile"),
        "mother_mobile": value("mother_mobile"),
        "blood_group": value("blood_group"),
        "blood_group_remarks": value("blood_group_remarks"),
        "country": value("country"),
        "nationality": value("nationality"),
        "income_group": value("income_group"),
        "income": str(holder.income) if holder.income is not None else "",
        "state": value("state"),
        "address": value("address"),
        "resume_link": value("resume_link"),
        "wants_bank_details": _wants_bank_details(rec, req),
        "bank_name": value("bank_name"),
        "bank_account_no": value("bank_account_no"),
        "ifsc_code": value("ifsc_code"),
        "editable": _editable_fields(rec, req),
        "request": req is not None,
    }
    if req is not None:
        data.update(chances_left=req.chances_left,
                    max_submissions=req.max_submissions,
                    submissions=req.submissions)
    return data


@csrf_exempt
@require_http_methods(["GET"])
def student_profile_completion(request):
    user = _user_from_request(request)
    if user is None:
        return JsonResponse({"success": False, "message": "Authentication required"}, status=401)
    rec, req = _get_student_record(user)
    if rec is None and req is None:
        return JsonResponse({"success": False, "message": "No student record found"}, status=404)
    return JsonResponse({"success": True, "data": _serialize(rec, req)})


@csrf_exempt
@require_http_methods(["POST", "PUT"])
def student_profile_image(request):
    """Replace the photo or the signature on its own, keeping the bytes as sent."""
    user = _user_from_request(request)
    if user is None:
        return JsonResponse({"success": False, "message": "Authentication required"}, status=401)
    rec, req = _get_student_record(user)
    if req is not None:
        # Counted: the photo and signature change only with a form submission.
        return JsonResponse(
            {"success": False,
             "message": "Change your photo or signature through the profile form"},
            status=403)
    if rec is None:
        return JsonResponse({"success": False, "message": "No student record found"}, status=404)

    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({"success": False, "message": "Invalid request data"}, status=400)

    kind = (data.get("kind") or "photo").strip().lower()
    if kind not in IMAGE_MAX_KB:
        return JsonResponse({"success": False, "message": "Unknown image"}, status=400)

    max_kb = IMAGE_MAX_KB[kind]
    image = data.get("image") or data.get(kind) or ""
    if ";base64," not in image:
        return JsonResponse(
            {"success": False, "message": "Please choose a PNG or JPEG image"}, status=400)

    blob, mime = _decode_base64_blob(image, max_kb=max_kb)
    if blob is None:
        return JsonResponse(
            {"success": False,
             "message": "{} must be a PNG or JPEG of up to {} KB".format(
                 kind.capitalize(), max_kb)},
            status=400)

    setattr(rec, kind + "_blob", blob)
    setattr(rec, kind + "_mime", mime)
    rec.save(update_fields=[kind + "_blob", kind + "_mime"])
    return JsonResponse({"success": True, kind: _student_image_url(rec, kind)})


@csrf_exempt
@require_http_methods(["POST", "PUT"])
def student_profile_update(request):
    """Save the fields a student is allowed to change on their own record."""
    user = _user_from_request(request)
    if user is None:
        return JsonResponse({"success": False, "message": "Authentication required"}, status=401)
    rec, req = _get_student_record(user)
    if rec is None and req is None:
        return JsonResponse({"success": False, "message": "No student record found"}, status=404)
    holder = rec if rec is not None else req

    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({"success": False, "message": "Invalid request data"}, status=400)

    allowed = set(_editable_fields(rec, req))
    known = set(ALWAYS_EDITABLE) | set(FILL_ONCE) | set(BANK_FIELDS)
    submitted = {k: v for k, v in data.items() if k in known}
    refused = sorted(set(submitted) - allowed)
    if refused:
        def why(field):
            if field in BANK_FIELDS:
                return "Bank details are collected for PG and PhD students only"
            return "This field can no longer be changed here"

        return JsonResponse(
            {"success": False,
             "errors": {f: why(f) for f in refused},
             "message": "Some of those fields cannot be edited"},
            status=400)

    def text(field):
        value = submitted.get(field)
        return value.strip() if isinstance(value, str) else ("" if value is None else str(value))

    errors = {}
    for field, label in (("aadhar_number", "Aadhaar number"), ("apaar_id", "APAAR ID")):
        if field in submitted and text(field) and not re.fullmatch(r"\d{12}", text(field)):
            errors[field] = "{} must be exactly 12 digits".format(label)

    if "hindi_name" in submitted and text("hindi_name"):
        value = text("hindi_name")
        if not (re.search(r"[\u0900-\u097F]", value)
                and re.fullmatch(r"[\u0900-\u097F\u200c\u200d\s.'-]+", value)):
            errors["hindi_name"] = "Name (Hindi) must be written in Devanagari, not English"

    phone = text("phone_number") if "phone_number" in submitted else (holder.phone_number or "")
    father_mobile = (text("father_mobile") if "father_mobile" in submitted
                     else (holder.father_mobile or ""))
    mother_mobile = (text("mother_mobile") if "mother_mobile" in submitted
                     else (holder.mother_mobile or ""))
    if phone and phone in (father_mobile, mother_mobile):
        errors["phone_number"] = "Your mobile number must not match a parent's mobile number"
    for field in ("phone_number", "father_mobile", "mother_mobile"):
        if field in submitted and text(field) and not re.fullmatch(r"\d{10}", text(field)):
            errors[field] = "Enter a 10-digit mobile number"

    if "resume_link" in submitted and text("resume_link"):
        link = text("resume_link")
        if not re.match(r"https://(drive|docs)\.google\.com/", link):
            errors["resume_link"] = (
                "Paste a Google Drive or Google Docs link starting with https://")

    if "ifsc_code" in submitted:
        submitted["ifsc_code"] = text("ifsc_code").upper()
        if text("ifsc_code") and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", text("ifsc_code")):
            errors["ifsc_code"] = "IFSC must be 11 characters, like SBIN0001234"

    if "bank_account_no" in submitted and text("bank_account_no"):
        if not re.fullmatch(r"\d{9,18}", text("bank_account_no")):
            errors["bank_account_no"] = "Account number must be 9 to 18 digits"

    if "parent_email" in submitted and text("parent_email"):
        try:
            validate_email(text("parent_email"))
        except ValidationError:
            errors["parent_email"] = "Enter a valid email address"

    income_value = None
    if "income" in submitted:
        income_value = _safe_decimal_conversion(text("income") or None)
        if text("income") and income_value is None:
            errors["income"] = "Income must be a valid number"

    blood_group = text("blood_group") if "blood_group" in submitted else (holder.blood_group or "")
    blood_remarks = (text("blood_group_remarks") if "blood_group_remarks" in submitted
                     else (holder.blood_group_remarks or ""))
    if blood_group == "Other" and not blood_remarks:
        errors["blood_group_remarks"] = "Please specify the blood group"

    if errors:
        return JsonResponse(
            {"success": False, "errors": errors, "message": "Please fix the highlighted fields"},
            status=400)

    for field in submitted:
        setattr(holder, field, income_value if field == "income" else text(field))
    holder.save()
    # a request student can change only the resume link here, which the
    # account does not hold, so their account is left as the office has it
    if req is None and rec is not None:
        sync_account_from_admission(rec)
    return JsonResponse({"success": True, "data": _serialize(rec, req),
                         "message": "Profile updated"})


@csrf_exempt
@require_http_methods(["POST", "PUT"])
def student_profile_completion_submit(request):
    user = _user_from_request(request)
    if user is None:
        return JsonResponse({"success": False, "message": "Authentication required"}, status=401)
    rec, req = _get_student_record(user)
    if rec is None and req is None:
        return JsonResponse({"success": False, "message": "No student record found"}, status=404)
    if req is not None and req.chances_left == 0:
        return JsonResponse({"success": False, "message": NO_CHANCES_LEFT}, status=403)
    holder = rec if rec is not None else req

    try:
        data = json.loads(request.body)
    except Exception:
        return JsonResponse({"success": False, "message": "Invalid request data"}, status=400)

    def text(field):
        value = data.get(field)
        return value.strip() if isinstance(value, str) else (value or "")

    errors = {}
    required = {
        "aadhar_number": "Aadhaar number",
        "apaar_id": "APAAR ID",
        "hindi_name": "Name (Hindi)",
        "phone_number": "Mobile number",
        "blood_group": "Blood group",
        "country": "Country",
        "nationality": "Nationality",
        "income_group": "Income group",
        "income": "Income",
        "state": "State",
        "address": "Address",
    }
    for field, label in required.items():
        if not text(field):
            errors[field] = "{} is required".format(label)

    aadhar = str(text("aadhar_number"))
    if aadhar and not re.fullmatch(r"\d{12}", aadhar):
        errors["aadhar_number"] = "Aadhaar number must be exactly 12 digits"

    apaar = str(text("apaar_id"))
    if apaar and not re.fullmatch(r"\d{12}", apaar):
        errors["apaar_id"] = "APAAR ID must be exactly 12 digits"

    # The Hindi name has to be in Devanagari: the Latin spelling is already the
    # name field, so a repeat of it here carries nothing.
    hindi_name = text("hindi_name")
    if hindi_name and not (
        re.search(r"[\u0900-\u097F]", hindi_name)
        and re.fullmatch(r"[\u0900-\u097F\u200c\u200d\s.'-]+", hindi_name)
    ):
        errors["hindi_name"] = "Name (Hindi) must be written in Devanagari, not English"

    phone = str(text("phone_number"))
    father_mobile = str(text("father_mobile"))
    mother_mobile = str(text("mother_mobile"))
    if not father_mobile and not mother_mobile:
        errors["father_mobile"] = "At least one of father's or mother's mobile is required"
    if phone and phone in (father_mobile, mother_mobile):
        errors["phone_number"] = "Your mobile number must not match a parent's mobile number"
    for field, value, label in (("phone_number", phone, "Mobile number"),
                                ("father_mobile", father_mobile, "Father's mobile"),
                                ("mother_mobile", mother_mobile, "Mother's mobile")):
        if value and not re.fullmatch(r"\d{10}", value):
            errors[field] = "{} must be exactly 10 digits".format(label)

    income_value = _safe_decimal_conversion(text("income") or None)
    if text("income") and income_value is None:
        errors["income"] = "Income must be a valid number"

    photo_val = data.get("photo") or ""
    signature_val = data.get("signature") or ""
    # read the images now, so one the server cannot store is refused before
    # anything is saved or counted
    images = {}
    for kind, value, label in (("photo", photo_val, "Photo"),
                               ("signature", signature_val, "Signature")):
        blob, mime = _decode_base64_blob(value, max_kb=IMAGE_MAX_KB[kind])
        images[kind] = (blob, mime)
        if ";base64," in value and blob is None:
            errors[kind] = "{} must be a PNG or JPEG of at most {} KB".format(
                label, IMAGE_MAX_KB[kind])
        elif not (blob or getattr(holder, kind + "_blob", None) or getattr(holder, kind, None)):
            errors[kind] = ("Passport photo is required" if kind == "photo"
                            else "Signature is required")

    wants_bank = _wants_bank_details(rec, req)
    bank_name = str(text("bank_name"))
    bank_account_no = str(text("bank_account_no"))
    ifsc_code = str(text("ifsc_code")).upper()
    if wants_bank:
        for field, label, given in (("bank_name", "Bank name", bank_name),
                                    ("bank_account_no", "Account number", bank_account_no),
                                    ("ifsc_code", "IFSC", ifsc_code)):
            if not given:
                errors[field] = "{} is required".format(label)
        if bank_account_no and not re.fullmatch(r"\d{9,18}", bank_account_no):
            errors["bank_account_no"] = "Account number must be 9 to 18 digits"
        if ifsc_code and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc_code):
            errors["ifsc_code"] = "IFSC must be 11 characters, like SBIN0001234"

    blood_group = text("blood_group")
    blood_remarks = text("blood_group_remarks")
    if blood_group == "Other" and not blood_remarks:
        errors["blood_group_remarks"] = "Please specify the blood group"

    if req is not None:
        category, dob = _request_category_and_dob(text, errors)
        pwd, pwd_category, pwd_remarks = _request_pwd(text, errors)

    if errors:
        return JsonResponse(
            {"success": False, "errors": errors, "message": "Please fix the highlighted fields"},
            status=400,
        )

    with transaction.atomic():
        if req is not None:
            # Locked, and re-read, so two submits at once cannot both spend a
            # chance; the count the form was loaded with tells a resubmit from
            # a stale tab apart from the real second chance.
            req = StudentProfileRequest.objects.select_for_update().get(pk=req.pk)
            if req.chances_left == 0:
                return JsonResponse({"success": False, "message": NO_CHANCES_LEFT}, status=403)
            expected = data.get("submissions")
            if expected is not None and str(expected).strip() != str(req.submissions):
                return JsonResponse({"success": False, "message": ALREADY_SUBMITTED},
                                    status=409)
            if rec is None:
                holder = req

        holder.aadhar_number = aadhar
        holder.apaar_id = apaar
        holder.hindi_name = hindi_name
        holder.phone_number = phone
        holder.blood_group = blood_group
        holder.blood_group_remarks = blood_remarks
        holder.country = text("country")
        holder.nationality = text("nationality")
        holder.income_group = text("income_group")
        holder.income = income_value
        holder.state = text("state")
        holder.address = text("address")
        holder.minority = text("minority")
        holder.parent_email = text("parent_email")
        holder.father_occupation = text("father_occupation")
        holder.mother_occupation = text("mother_occupation")
        holder.father_mobile = father_mobile
        holder.mother_mobile = mother_mobile

        _photo_blob, _photo_mime = images["photo"]
        if _photo_blob is not None:
            holder.photo_blob = _photo_blob
            holder.photo_mime = _photo_mime
        _sign_blob, _sign_mime = images["signature"]
        if _sign_blob is not None:
            holder.signature_blob = _sign_blob
            holder.signature_mime = _sign_mime

        if wants_bank:
            holder.bank_name = bank_name
            holder.bank_account_no = bank_account_no
            holder.ifsc_code = ifsc_code

        if req is not None:
            holder.category = category
            holder.date_of_birth = dob
            holder.pwd = pwd
            holder.pwd_category = pwd_category
            holder.pwd_category_remarks = pwd_remarks

        if req is not None:
            now = timezone.now()
            req.submissions += 1
            req.first_submitted_at = req.first_submitted_at or now
            req.last_submitted_at = now

        if rec is not None:
            rec.profile_completed = True
            rec.save()
        if req is not None:
            req.save()
            # name, gender and parents stay as the account has them (the
            # office may have corrected them); what the student confirmed moves
            _copy_to_account(req.student.id, holder)
        else:
            sync_account_from_admission(rec)
    return JsonResponse({"success": True, "message": "Profile completed successfully"})


def _copy_to_account(extra, holder):
    """For a student with a profile request, the submitted phone, address,
    date of birth, category and PWD go onto the account (ExtraInfo and Student);
    name, gender and parents stay as the account has them, whether the
    details sit on the request or an admission record."""
    changed = []
    phone = _digits(holder.phone_number)
    if phone and extra.phone_no != phone:
        extra.phone_no = phone
        changed.append("phone_no")
    address = _clean(holder.address)
    if address and extra.address != address:
        extra.address = address
        changed.append("address")
    dob = holder.date_of_birth
    if dob and extra.date_of_birth != dob:
        extra.date_of_birth = dob
        changed.append("date_of_birth")
    if changed:
        extra.save(update_fields=changed)
    student = {}
    category = holder.category
    if category:
        # the account keeps four categories and marks EWS with a flag
        student.update(category=reservation_category(category), is_ews=category == "EWS")
    if holder.pwd in ("YES", "NO"):
        student["is_pwd"] = holder.pwd == "YES"
    if student:
        Student.objects.filter(id=extra).update(**student)
