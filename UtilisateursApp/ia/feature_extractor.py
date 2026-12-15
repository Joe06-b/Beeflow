import math
import requests
from django.utils import timezone
from UtilisateursApp.ia.history import get_profil, hash_ip


def get_client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")


def parse_user_agent(ua_string):
    """Extraction locale légère du navigateur, OS et type d'appareil."""
    ua = (ua_string or "").lower()

    if "edg/" in ua:
        browser = "Edge"
    elif "chrome/" in ua and "chromium" not in ua:
        browser = "Chrome"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "safari/" in ua and "chrome/" not in ua:
        browser = "Safari"
    else:
        browser = "Other"

    if "windows" in ua:
        os_name = "Windows"
    elif "android" in ua:
        os_name = "Android"
    elif "iphone" in ua or "ipad" in ua:
        os_name = "iOS"
    elif "mac os" in ua or "macintosh" in ua:
        os_name = "macOS"
    elif "linux" in ua:
        os_name = "Linux"
    else:
        os_name = "Other"

    if "mobile" in ua or "android" in ua or "iphone" in ua:
        device = "Mobile"
    elif "tablet" in ua or "ipad" in ua:
        device = "Tablet"
    else:
        device = "Desktop"

    return browser, os_name, device


def build_login_context(request):
    now = timezone.localtime()
    browser, os_name, device = parse_user_agent(request.META.get("HTTP_USER_AGENT", ""))
    real_country = request.POST.get("browser_country", "").strip()
    real_location = request.POST.get("browser_location", "").strip()
    ip_addr = get_client_ip(request)
    if not real_country or not real_location:
        try:
            url = (
                "http://ip-api.com/json/?fields=status,country,regionName,city"
                if ip_addr in ("", "127.0.0.1", "::1")
                else f"http://ip-api.com/json/{ip_addr}?fields=status,country,regionName,city"
            )
            geo = requests.get(url, timeout=1.5).json()
            if geo.get("status") == "success":
                real_country = real_country or geo.get("country", "")
                parts = [geo.get("city", ""), geo.get("regionName", "")]
                real_location = real_location or ", ".join(p for p in parts if p)
        except Exception:
            pass
    pays_display = real_country
    emplacement_display = real_location
    return {
        "ip": get_client_ip(request),
        "country": "",  # Non disponible localement sans base GeoIP
        "asn": "",      # Non disponible localement sans base ASN
        "pays_display": pays_display,
        "emplacement_display": emplacement_display,
        "browser": browser,
        "os": os_name,
        "device": device,
        "hour": now.hour,
        "timestamp": now.timestamp(),
    }


def extract_features(user, context, feature_order):
    """Construit le vecteur des 17 variables comportementales dans l'ordre exact de model_config.json."""
    profil = get_profil(user)
    prev_count = profil["login_count"]
    is_first = 1.0 if prev_count == 0 else 0.0

    ip_h = hash_ip(context.get("ip", ""))
    country = context.get("country", "")
    asn = context.get("asn", "")

    if is_first:
        ip_changed = 0.0
        is_new_ip = 0.0
        country_changed = 0.0
        is_new_country = 0.0
        asn_changed = 0.0
        is_new_asn = 0.0
        is_new_device = 0.0
        is_new_browser = 0.0
        is_new_os = 0.0
        hour_deviation = 0.0
        time_since_last_log = 0.0
    else:
        ip_changed = 1.0 if (ip_h and profil["last_ip_hash"] and ip_h != profil["last_ip_hash"]) else 0.0
        is_new_ip = 1.0 if (ip_h and ip_h not in profil["known_ip_hashes"]) else 0.0
        country_changed = 1.0 if (country and profil["last_country"] and country != profil["last_country"]) else 0.0
        is_new_country = 1.0 if (country and country not in profil["known_countries"]) else 0.0
        asn_changed = 1.0 if (asn and profil["last_asn"] and asn != profil["last_asn"]) else 0.0
        is_new_asn = 1.0 if (asn and asn not in profil["known_asns"]) else 0.0
        is_new_device = 1.0 if context["device"] not in profil["known_devices"] else 0.0
        is_new_browser = 1.0 if context["browser"] not in profil["known_browsers"] else 0.0
        is_new_os = 1.0 if context["os"] not in profil["known_os"] else 0.0

        hours = profil["login_hours"]
        if hours:
            mean_hour = sum(hours) / len(hours)
            diff = abs(context["hour"] - mean_hour)
            hour_deviation = min(diff, 24.0 - diff)
        else:
            hour_deviation = 0.0

        if profil["last_login_ts"]:
            delta_sec = max(0.0, context["timestamp"] - float(profil["last_login_ts"]))
            time_since_last_log = math.log1p(delta_sec)
        else:
            time_since_last_log = 0.0

    failed_count = profil["failed_count"]
    total_attempts = prev_count + failed_count
    prev_failure_rate = (failed_count / total_attempts) if total_attempts > 0 else 0.0
    prev_failed_flag = 1.0 if profil["last_attempt_failed"] else 0.0

    now_ts = context["timestamp"]
    recent = profil["recent_login_timestamps"]
    logins_1h = sum(1 for ts in recent if ts >= now_ts - 3600.0)
    logins_24h = sum(1 for ts in recent if ts >= now_ts - 86400.0)

    values_map = {
        "is_first_login": is_first,
        "prev_login_count_log": math.log1p(prev_count),
        "ip_changed": ip_changed,
        "is_new_ip": is_new_ip,
        "country_changed": country_changed,
        "is_new_country": is_new_country,
        "asn_changed": asn_changed,
        "is_new_asn": is_new_asn,
        "is_new_device": is_new_device,
        "is_new_browser": is_new_browser,
        "is_new_os": is_new_os,
        "hour_deviation": float(hour_deviation),
        "time_since_last_login_log": time_since_last_log,
        "prev_failed_flag": prev_failed_flag,
        "prev_failure_rate": float(prev_failure_rate),
        "logins_last_1h_log": math.log1p(logins_1h),
        "logins_last_24h_log": math.log1p(logins_24h),
    }

    return [values_map[name] for name in feature_order], values_map
