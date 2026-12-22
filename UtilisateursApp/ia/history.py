import hashlib
from django.db import transaction
from django.utils import timezone
from UtilisateursApp.models import Utilisateur


def hash_ip(ip_address):
    """Retourne un hash SHA-256 tronqué de l'IP pour éviter de stocker l'IP en clair."""
    if not ip_address:
        return ""
    return hashlib.sha256(ip_address.encode("utf-8")).hexdigest()[:16]


def get_profil(user):
    """Retourne une copie normalisée de user.profil_comportemental."""
    raw = user.profil_comportemental if isinstance(user.profil_comportemental, dict) else {}
    return {
        "login_count": int(raw.get("login_count", 0)),
        "failed_count": int(raw.get("failed_count", 0)),
        "last_login_ts": raw.get("last_login_ts"),
        "last_ip_hash": raw.get("last_ip_hash", ""),
        "last_country": raw.get("last_country", ""),
        "last_asn": raw.get("last_asn", ""),
        "known_ip_hashes": list(raw.get("known_ip_hashes", [])),
        "known_countries": list(raw.get("known_countries", [])),
        "known_asns": list(raw.get("known_asns", [])),
        "known_devices": list(raw.get("known_devices", [])),
        "known_browsers": list(raw.get("known_browsers", [])),
        "known_os": list(raw.get("known_os", [])),
        "login_hours": list(raw.get("login_hours", [])),
        "recent_login_timestamps": list(raw.get("recent_login_timestamps", [])),
        "last_attempt_failed": bool(raw.get("last_attempt_failed", False)),
    }


def _append_unique(items, value):
    if value and value not in items:
        items.append(value)


def record_login_success(user, context):
    """Met à jour profil_comportemental après une connexion réussie."""
    now_ts = context["timestamp"]
    cutoff_24h = now_ts - 86400.0
    ip_h = hash_ip(context.get("ip", ""))

    with transaction.atomic():
        locked_user = Utilisateur.objects.select_for_update().get(pk=user.pk)
        profil = get_profil(locked_user)
        profil["login_count"] += 1
        profil["last_login_ts"] = now_ts
        profil["last_ip_hash"] = ip_h
        profil["last_country"] = context.get("country", "")
        profil["last_asn"] = context.get("asn", "")
        profil["last_attempt_failed"] = False

        _append_unique(profil["known_ip_hashes"], ip_h)
        _append_unique(profil["known_countries"], context.get("country", ""))
        _append_unique(profil["known_asns"], context.get("asn", ""))
        _append_unique(profil["known_devices"], context.get("device", ""))
        _append_unique(profil["known_browsers"], context.get("browser", ""))
        _append_unique(profil["known_os"], context.get("os", ""))

        profil["login_hours"].append(int(context["hour"]))
        recent = [ts for ts in profil["recent_login_timestamps"] if ts >= cutoff_24h]
        recent.append(now_ts)
        profil["recent_login_timestamps"] = recent

        locked_user.profil_comportemental = profil
        locked_user.save(update_fields=["profil_comportemental"])


def record_login_failure(username):
    """Enregistre un échec d'identifiants sans toucher aux comptes inactifs/suspendus."""
    if not username:
        return
    now_ts = timezone.now().timestamp()
    cutoff_24h = now_ts - 86400.0
    with transaction.atomic():
        user = Utilisateur.objects.select_for_update().filter(username=username).first()
        if not user or user.statut != "actif" or not user.is_active:
            return
        profil = get_profil(user)
        profil["failed_count"] += 1
        profil["last_attempt_failed"] = True
        profil["recent_login_timestamps"] = [
            ts for ts in profil["recent_login_timestamps"] if ts >= cutoff_24h
        ]
        user.profil_comportemental = profil
        user.save(update_fields=["profil_comportemental"])
