import csv
import json
from django.shortcuts import render, redirect, get_object_or_404
from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, TemplateView
from django.urls import reverse_lazy, reverse
from django.http import HttpResponseRedirect, HttpResponse, JsonResponse
from django.db import transaction
from django.db.models import Count, Q, F
from django.utils import timezone
from django.utils.translation import gettext as _
from datetime import timedelta
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import (
    Utilisateur,
    Admin,
    Apiculteur,
    Responsable,
    HistoriqueUtilisateur,
    ActionHistoriqueUtilisateur,
    EvenementSecurite,
    StatutEvenementSecurite,
    AppareilBloque,
)


def _valeurs_historiques_utilisateur(u):
    return {
        "username": ("Nom d'utilisateur", u.username or "—"),
        "first_name": ("Prénom", u.first_name or "—"),
        "last_name": ("Nom", u.last_name or "—"),
        "email": ("E-mail", u.email or "—"),
        "telephone": ("Téléphone", u.telephone or "—"),
        "sexe": ("Sexe", u.get_sexe_display() if u.sexe else "—"),
        "role": ("Rôle", u.get_role_display() if u.role else "—"),
        "statut": ("Statut", u.get_statut_display() if u.statut else "—"),
    }
from .forms import UtilisateurCreationForm, UtilisateurChangeForm, PremiereConnexionForm,BeeFlowAuthenticationForm,ModifierMonCompteForm
from .face_utils import process_and_encode_face, authenticate_face
from .ia.detector import evaluate_login
from .ia.history import record_login_success, record_login_failure, hash_ip
from django.views.decorators.http import require_POST
from django.contrib.auth.views import LoginView as DjangoLoginView
from .mixins import AdminRequisMixin
from django.contrib.auth.mixins import LoginRequiredMixin



# Synchroniser l'utilisateur avec sa classe fille selon son rôle
def synchroniser_role(utilisateur, data):

    configuration = {
        'admin': (Admin, 'admin', 'date_nomination'),
        'apiculteur': (Apiculteur, 'apiculteur', 'specialite'),
        'responsable': (Responsable, 'responsable', 'niveau_experience')
    }

    modele_cible, relation_cible, champ_specifique = configuration[utilisateur.role]
    enfant_cible = None

    # Récupérer la classe fille existante et supprimer les anciennes
    for modele, relation, champ in configuration.values():
        try:
            enfant = getattr(utilisateur, relation)
        except modele.DoesNotExist:
            continue

        if modele == modele_cible:
            enfant_cible = enfant
        else:
            enfant.delete(keep_parents=True)

    # Créer la classe fille si elle n'existe pas
    if enfant_cible is None:
        enfant_cible = modele_cible(utilisateur_ptr=utilisateur)

    # Copier les champs hérités depuis Utilisateur
    for champ in Utilisateur._meta.concrete_fields:
        if not champ.primary_key:
            setattr(
                enfant_cible,
                champ.attname,
                getattr(utilisateur, champ.attname)
            )

    # Affecter le champ spécifique au rôle
    setattr(enfant_cible, champ_specifique, data.get(champ_specifique))

    enfant_cible.save()


# 1. Liste des utilisateurs
class UtilisateurListView(ListView):
    model = Utilisateur
    template_name = 'backoffice/Utilisateurs/utilisateur_list.html'
    context_object_name = 'utilisateurs'
    ordering = ['-created_at']
    paginate_by = 10
    extra_context = {'active_page': 'utilisateurs', 'page_title': 'Gestion des utilisateurs'}

    def get_queryset(self):
        queryset = super().get_queryset()

        username = self.request.GET.get('username', '').strip()
        role = self.request.GET.get('role', '').strip()
        sexe = self.request.GET.get('sexe', '').strip()
        statut = self.request.GET.get('statut', '').strip()
        tri = self.request.GET.get('tri', '').strip()
        tri_statut = self.request.GET.get('tri_statut', '').strip()

        if username:
            queryset = queryset.filter(
                Q(username__icontains=username) |
                Q(first_name__icontains=username) |
                Q(last_name__icontains=username) |
                Q(email__icontains=username)
            )

        if role:
            queryset = queryset.filter(role=role)

        if sexe:
            queryset = queryset.filter(sexe=sexe)

        if statut:
            queryset = queryset.filter(statut=statut)

        if tri == 'statut_asc' or tri_statut == 'asc':
            queryset = queryset.order_by('statut')
        elif tri == 'statut_desc' or tri_statut == 'desc':
            queryset = queryset.order_by('-statut')
        elif tri == 'nom_asc':
            queryset = queryset.order_by('first_name', 'last_name', 'username')
        elif tri == 'nom_desc':
            queryset = queryset.order_by('-first_name', '-last_name', '-username')
        elif tri == 'ancien':
            queryset = queryset.order_by('created_at')
        else:
            queryset = queryset.order_by('-created_at')

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop('page', None)
        context['params'] = params.urlencode()
        context['filtres_actifs'] = bool(
            self.request.GET.get('username') or
            self.request.GET.get('role') or
            self.request.GET.get('sexe') or
            self.request.GET.get('statut') or
            self.request.GET.get('tri') or
            self.request.GET.get('tri_statut')
        )
        return context


# Export CSV des utilisateurs (respecte les filtres actifs)
def utilisateur_export_csv(request):
    username = request.GET.get('username', '').strip()
    role = request.GET.get('role', '').strip()
    sexe = request.GET.get('sexe', '').strip()
    statut = request.GET.get('statut', '').strip()
    tri = request.GET.get('tri', '').strip()
    tri_statut = request.GET.get('tri_statut', '').strip()

    queryset = Utilisateur.objects.all()

    if username:
        queryset = queryset.filter(
            Q(username__icontains=username) |
            Q(first_name__icontains=username) |
            Q(last_name__icontains=username) |
            Q(email__icontains=username)
        )

    if role:
        queryset = queryset.filter(role=role)

    if sexe:
        queryset = queryset.filter(sexe=sexe)

    if statut:
        queryset = queryset.filter(statut=statut)

    if tri == 'statut_asc' or tri_statut == 'asc':
        queryset = queryset.order_by('statut')
    elif tri == 'statut_desc' or tri_statut == 'desc':
        queryset = queryset.order_by('-statut')
    elif tri == 'nom_asc':
        queryset = queryset.order_by('first_name', 'last_name', 'username')
    elif tri == 'nom_desc':
        queryset = queryset.order_by('-first_name', '-last_name', '-username')
    elif tri == 'ancien':
        queryset = queryset.order_by('created_at')
    else:
        queryset = queryset.order_by('-created_at')

    nom = f"utilisateurs_{timezone.localdate():%Y%m%d}.csv"
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{nom}"'
    response.write("\ufeff")  # BOM pour accents corrects dans Excel

    writer = csv.writer(response, delimiter=";")
    writer.writerow([
        "ID",
        "Nom d'utilisateur",
        "Prénom",
        "Nom",
        "Email",
        "Téléphone",
        "Sexe",
        "Date de naissance",
        "Rôle",
        "Statut",
        "Info spécifique rôle",
        "Date de création"
    ])

    for u in queryset:
        info_role = ""
        if u.role == 'admin':
            try:
                date_nom = u.admin.date_nomination
                info_role = f"Nomination: {date_nom.strftime('%d/%m/%Y')}" if date_nom else ""
            except Exception:
                pass
        elif u.role == 'apiculteur':
            try:
                info_role = f"Spécialité: {u.apiculteur.specialite or ''}"
            except Exception:
                pass
        elif u.role == 'responsable':
            try:
                info_role = f"Expérience: {u.responsable.get_niveau_experience_display() if u.responsable.niveau_experience else ''}"
            except Exception:
                pass

        date_creation = timezone.localtime(u.created_at).strftime('%d/%m/%Y') if u.created_at else ""
        date_naissance = u.date_naissance.strftime('%d/%m/%Y') if u.date_naissance else ""

        writer.writerow([
            u.id,
            u.username,
            u.first_name,
            u.last_name,
            u.email,
            u.telephone or "",
            u.get_sexe_display() if hasattr(u, 'get_sexe_display') and u.sexe else (u.sexe or ""),
            date_naissance,
            u.get_role_display() if hasattr(u, 'get_role_display') else u.role,
            u.get_statut_display() if hasattr(u, 'get_statut_display') else u.statut,
            info_role,
            date_creation
        ])

    return response


# 2. Statistiques des utilisateurs
class UtilisateurStatistiquesView(TemplateView):
    template_name = 'backoffice/Utilisateurs/statistiques.html'
    extra_context = {'active_page': 'utilisateurs', 'page_title': 'Statistiques des utilisateurs'}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()

        total = Utilisateur.objects.count()
        nb_actifs = Utilisateur.objects.filter(statut='actif').count()
        nb_inactifs = Utilisateur.objects.filter(statut='inactif').count()
        nb_suspendus = Utilisateur.objects.filter(statut='suspendu').count()

        nb_apiculteurs = Utilisateur.objects.filter(role='apiculteur').count()
        nb_admins = Utilisateur.objects.filter(role='admin').count()
        nb_responsables = Utilisateur.objects.filter(role='responsable').count()

        nb_hommes = Utilisateur.objects.filter(sexe='homme').count()
        nb_femmes = Utilisateur.objects.filter(sexe='femme').count()
        nb_non_specifie = max(0, total - (nb_hommes + nb_femmes))

        il_y_a_30j = now - timedelta(days=30)
        nouveaux_30j = Utilisateur.objects.filter(created_at__gte=il_y_a_30j).count()

        taux_actifs = round((nb_actifs / total * 100), 1) if total > 0 else 0
        taux_apiculteurs = round((nb_apiculteurs / total * 100), 1) if total > 0 else 0

        # Évolution mensuelle sur les 6 derniers mois
        evolution_labels = []
        evolution_data = []
        noms_mois = ["", _("Jan"), _("Fév"), _("Mar"), _("Avr"), _("Mai"), _("Juin"), _("Juil"), _("Août"), _("Sep"), _("Oct"), _("Nov"), _("Déc")]
        for i in range(5, -1, -1):
            annee = now.year
            mois = now.month - i
            while mois <= 0:
                mois += 12
                annee -= 1
            debut_mois = timezone.datetime(annee, mois, 1, tzinfo=timezone.get_current_timezone())
            if mois == 12:
                fin_mois = timezone.datetime(annee + 1, 1, 1, tzinfo=timezone.get_current_timezone())
            else:
                fin_mois = timezone.datetime(annee, mois + 1, 1, tzinfo=timezone.get_current_timezone())

            nb = Utilisateur.objects.filter(created_at__gte=debut_mois, created_at__lt=fin_mois).count()
            evolution_labels.append(f"{noms_mois[mois]} {annee}")
            evolution_data.append(nb)

        # Spécialités d'apiculteurs
        specialites_qs = Apiculteur.objects.exclude(specialite__isnull=True).exclude(specialite='').values('specialite').annotate(nb=Count('id')).order_by('-nb')[:5]
        top_specialites = [{'nom': s['specialite'], 'nb': s['nb']} for s in specialites_qs]

        # Niveaux d'expérience des responsables
        exp_dict = {'debutant': 0, 'intermediaire': 0, 'experimente': 0}
        for r in Responsable.objects.all():
            if r.niveau_experience in exp_dict:
                exp_dict[r.niveau_experience] += 1
        niveaux_exp = [
            {'nom': _('Débutant'), 'nb': exp_dict['debutant']},
            {'nom': _('Intermédiaire'), 'nb': exp_dict['intermediaire']},
            {'nom': _('Expérimenté'), 'nb': exp_dict['experimente']},
        ]

        derniers = Utilisateur.objects.order_by('-created_at')[:6]

        stats = {
            'total': total,
            'nb_actifs': nb_actifs,
            'taux_actifs': taux_actifs,
            'nb_inactifs': nb_inactifs,
            'nb_suspendus': nb_suspendus,
            'nb_apiculteurs': nb_apiculteurs,
            'taux_apiculteurs': taux_apiculteurs,
            'nb_admins': nb_admins,
            'nb_responsables': nb_responsables,
            'nb_hommes': nb_hommes,
            'nb_femmes': nb_femmes,
            'nb_non_specifie': nb_non_specifie,
            'nouveaux_30j': nouveaux_30j,
            'top_specialites': top_specialites,
            'niveaux_exp': niveaux_exp,
            'derniers': derniers,
        }

        graphiques = {
            'roles': {
                'labels': [_('Apiculteurs'), _('Responsables'), _('Administrateurs')],
                'data': [nb_apiculteurs, nb_responsables, nb_admins],
            },
            'statuts': {
                'labels': [_('Actifs'), _('Inactifs'), _('Suspendus')],
                'data': [nb_actifs, nb_inactifs, nb_suspendus],
            },
            'sexes': {
                'labels': [_('Hommes'), _('Femmes'), _('Non spécifié')],
                'data': [nb_hommes, nb_femmes, nb_non_specifie],
            },
            'evolution': {
                'labels': evolution_labels,
                'data': evolution_data,
            }
        }

        context['stats'] = stats
        context['graphiques'] = graphiques
        context['onglet'] = 'stats'
        return context


# 3. Détails d'un utilisateur
class UtilisateurDetailView(DetailView):
    model = Utilisateur
    template_name = 'backoffice/Utilisateurs/utilisateur_detail.html'
    context_object_name = 'utilisateur'
    extra_context = {'active_page': 'utilisateurs', 'page_title': 'Détail utilisateur'}


# 3. Ajouter un utilisateur
class UtilisateurCreateView(CreateView):
    model = Utilisateur
    form_class = UtilisateurCreationForm
    template_name = 'backoffice/Utilisateurs/utilisateur_form.html'
    success_url = reverse_lazy('utilisateurs:liste')
    extra_context = {'active_page': 'utilisateurs', 'page_title': 'Ajouter un utilisateur'}

    @transaction.atomic
    def form_valid(self, form):
        self.object = form.save()
        synchroniser_role(self.object, form.cleaned_data)
        HistoriqueUtilisateur.enregistrer(
            self.object,
            ActionHistoriqueUtilisateur.AJOUT,
            auteur=self.request.user,
        )
        if 'enregistrer_et_ajouter' in self.request.POST:
            return redirect('utilisateurs:ajouter')
        return HttpResponseRedirect(self.get_success_url())


# 4. Modifier un utilisateur
class UtilisateurUpdateView(UpdateView):
    model = Utilisateur
    form_class = UtilisateurChangeForm
    template_name = 'backoffice/Utilisateurs/utilisateur_form.html'
    context_object_name = 'utilisateur'
    success_url = reverse_lazy('utilisateurs:liste')
    extra_context = {'active_page': 'utilisateurs', 'page_title': 'Modifier un utilisateur'}

    @transaction.atomic
    def form_valid(self, form):
        avant = _valeurs_historiques_utilisateur(self.get_object())
        self.object = form.save()
        synchroniser_role(self.object, form.cleaned_data)
        apres = _valeurs_historiques_utilisateur(self.object)
        changements = {
            champ: {"label": label, "avant": val_avant, "apres": apres[champ][1]}
            for champ, (label, val_avant) in avant.items()
            if val_avant != apres[champ][1]
        }
        HistoriqueUtilisateur.enregistrer(
            self.object,
            ActionHistoriqueUtilisateur.MODIFICATION,
            auteur=self.request.user,
            changements=changements,
        )
        return HttpResponseRedirect(self.get_success_url())


# 5. Supprimer un utilisateur
class UtilisateurDeleteView(DeleteView):
    model = Utilisateur
    template_name = 'backoffice/Utilisateurs/utilisateur_confirm_delete.html'
    context_object_name = 'utilisateur'
    success_url = reverse_lazy('utilisateurs:liste')
    extra_context = {'active_page': 'utilisateurs', 'page_title': 'Supprimer un utilisateur'}

    def form_valid(self, form):
        HistoriqueUtilisateur.enregistrer(
            self.get_object(),
            ActionHistoriqueUtilisateur.SUPPRESSION,
            auteur=self.request.user,
        )
        return super().form_valid(form)


# 6. Historique des actions utilisateurs
class UtilisateurHistoriqueView(ListView):
    model = HistoriqueUtilisateur
    template_name = 'backoffice/Utilisateurs/historique.html'
    context_object_name = 'historiques'
    paginate_by = 12
    extra_context = {
        'active_page': 'utilisateurs',
        'page_title': 'Historique des utilisateurs',
        'onglet': 'historique',
        'actions_historique': ActionHistoriqueUtilisateur.choices,
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        q = self.request.GET.get('q', '').strip()
        action = self.request.GET.get('action', '').strip()
        if q:
            queryset = queryset.filter(
                Q(nom_utilisateur__icontains=q) | Q(auteur__icontains=q)
            )
        if action:
            queryset = queryset.filter(action=action)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        params = self.request.GET.copy()
        params.pop('page', None)
        context['params'] = params.urlencode()
        context['nb_resultats'] = self.object_list.count()
        return context


class HistoriqueUtilisateurDeleteView(DeleteView):
    model = HistoriqueUtilisateur
    success_url = reverse_lazy('utilisateurs:historique')

    def get(self, request, *args, **kwargs):
        return redirect('utilisateurs:historique')


# 7. Dashboard & détail BeeFlow Security (connexions suspectes)
class SecuriteDashboardView(ListView):
    model = EvenementSecurite
    template_name = 'backoffice/Utilisateurs/securite.html'
    context_object_name = 'evenements'
    paginate_by = 15
    extra_context = {
        'active_page': 'utilisateurs',
        'page_title': 'Sécurité & Connexions suspectes',
        'onglet': 'securite',
        'statuts_securite': StatutEvenementSecurite.choices,
    }

    def get_queryset(self):
        queryset = super().get_queryset()
        q = self.request.GET.get('q', '').strip()
        statut = self.request.GET.get('statut', '').strip()
        periode = self.request.GET.get('periode', '').strip()
        risque = self.request.GET.get('risque', '').strip()
        if q:
            queryset = queryset.filter(
                Q(nom_utilisateur__icontains=q)
                | Q(navigateur__icontains=q)
                | Q(os__icontains=q)
            )
        if statut:
            queryset = queryset.filter(statut=statut)
        if periode == '1h':
            queryset = queryset.filter(date_evenement__gte=timezone.now() - timedelta(hours=1))
        elif periode == '24h':
            queryset = queryset.filter(date_evenement__gte=timezone.now() - timedelta(hours=24))
        elif periode == '7j':
            queryset = queryset.filter(date_evenement__gte=timezone.now() - timedelta(days=7))
        elif periode == '30j':
            queryset = queryset.filter(date_evenement__gte=timezone.now() - timedelta(days=30))
        if risque == 'eleve':
            queryset = queryset.filter(score__isnull=False, seuil__isnull=False, score__gte=F('seuil'))
        elif risque == 'normal':
            queryset = queryset.filter(score__isnull=False, seuil__isnull=False, score__lt=F('seuil'))
        elif risque == 'indisponible':
            queryset = queryset.filter(score__isnull=True)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        all_events = EvenementSecurite.objects.all()
        total = all_events.count()
        suspects = all_events.exclude(statut=StatutEvenementSecurite.NORMAL).count()
        valides = all_events.filter(statut=StatutEvenementSecurite.VALIDEE_FACEID).count()
        refuses = all_events.filter(
            statut__in=[
                StatutEvenementSecurite.REFUSEE_FACEID,
                StatutEvenementSecurite.REFUSEE_SANS_FACEID,
                StatutEvenementSecurite.EXPIREE,
            ]
        ).count()
        context['stats_securite'] = {
            'total': total,
            'suspects': suspects,
            'valides': valides,
            'refuses': refuses,
            'normaux': all_events.filter(statut=StatutEvenementSecurite.NORMAL).count(),
        }
        params = self.request.GET.copy()
        params.pop('page', None)
        context['params'] = params.urlencode()
        blocked_set = set(
            AppareilBloque.objects.values_list('ip_hash', 'navigateur', 'os', 'appareil')
        )
        for ev in context['evenements']:
            ev.is_device_blocked = (ev.ip_hash, ev.navigateur, ev.os, ev.appareil) in blocked_set
        return context


@require_POST
def securite_autoriser_view(request, pk):
    ev = get_object_or_404(EvenementSecurite, pk=pk)
    if ev.statut == StatutEvenementSecurite.EN_ATTENTE_FACEID:
        ev.statut = StatutEvenementSecurite.AUTORISEE_ADMIN
        ev.save(update_fields=['statut'])
        messages.success(request, f"Connexion de {ev.nom_utilisateur} autorisée sans Face ID.")
    return redirect('utilisateurs:securite')


@require_POST
def securite_basculer_blocage_appareil_view(request, pk):
    ev = get_object_or_404(EvenementSecurite, pk=pk)
    appareil, created = AppareilBloque.objects.get_or_create(
        ip_hash=ev.ip_hash,
        navigateur=ev.navigateur,
        os=ev.os,
        appareil=ev.appareil,
    )
    if created:
        if ev.statut == StatutEvenementSecurite.EN_ATTENTE_FACEID:
            ev.statut = StatutEvenementSecurite.APPAREIL_BLOQUE
            ev.save(update_fields=['statut'])
        messages.warning(request, f"Appareil de {ev.nom_utilisateur} bloqué.")
    else:
        appareil.delete()
        messages.success(request, f"Appareil de {ev.nom_utilisateur} réactivé.")
    return redirect('utilisateurs:securite')


@require_POST
def securite_supprimer_view(request, pk):
    ev = get_object_or_404(EvenementSecurite, pk=pk)
    ev.delete()
    messages.success(request, "Tentative de connexion supprimée.")
    return redirect('utilisateurs:securite')


class SecuriteDetailView(DetailView):
    model = EvenementSecurite
    template_name = 'backoffice/Utilisateurs/securite_detail.html'
    context_object_name = 'evenement'
    extra_context = {
        'active_page': 'utilisateurs',
        'page_title': 'Détail de la connexion',
        'onglet': 'securite',
    }



@login_required
def dispatch_apres_connexion(request):
    user = request.user

    if user.premiere_connexion:
        return redirect('premiere_connexion')

    if user.role == 'admin':
        return redirect('dashboard')

    return redirect('espace')


@login_required
def premiere_connexion_view(request):
    user = request.user

    if not user.premiere_connexion:
        return redirect('dispatch_connexion')

    if request.method == 'POST':
        form = PremiereConnexionForm(user, request.POST)
        
        if form.is_valid():
            form.save()

            face_data = form.cleaned_data.get('face_data')
            success, msg, payload = process_and_encode_face(face_data)

            if not success:
                messages.error(request, msg)
                return render(
                    request,
                    'registration/premiere_connexion.html',
                    {
                        'form': form,
                        'utilisateur': user,
                        'page_title': 'Première connexion'
                    }
                )

            user.face_encoding = payload
            user.face_configured = True
            user.premiere_connexion = False
            user.save()

            messages.success(
                request,
                "Votre compte a été configuré avec succès."
            )

            return redirect('dispatch_connexion')

    else:
        form = PremiereConnexionForm(user)

    return render(
        request,
        'registration/premiere_connexion.html',
        {
            'form': form,
            'utilisateur': user,
            'page_title': 'Première connexion'
        }
    )


@require_POST
def login_face_api(request):
    try:
        data = json.loads(request.body)
        image_base64 = data.get('image', '')
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({
            'success': False,
            'error': 'Données invalides.'
        }, status=400)

    if not image_base64:
        return JsonResponse({
            'success': False,
            'error': 'Aucune image reçue.'
        }, status=400)

    pending_user_id = request.session.get('ato_pending_user_id')
    is_ato_challenge = pending_user_id is not None

    if is_ato_challenge:
        expires_at = request.session.get('ato_pending_expires_at', 0)
        attempts = int(request.session.get('ato_pending_attempts', 0))
        if timezone.now().timestamp() > expires_at:
            event_id = request.session.get('ato_pending_event_id')
            if event_id:
                EvenementSecurite.objects.filter(pk=event_id).update(statut=StatutEvenementSecurite.EXPIREE)
            for k in list(request.session.keys()):
                if k.startswith('ato_pending_'):
                    request.session.pop(k, None)
            return JsonResponse({
                'success': False,
                'error': 'Le délai de vérification Face ID a expiré. Veuillez vous reconnecter.'
            }, status=403)
        if attempts >= 5:
            event_id = request.session.get('ato_pending_event_id')
            if event_id:
                EvenementSecurite.objects.filter(pk=event_id).update(statut=StatutEvenementSecurite.REFUSEE_FACEID)
            for k in list(request.session.keys()):
                if k.startswith('ato_pending_'):
                    request.session.pop(k, None)
            return JsonResponse({
                'success': False,
                'error': 'Trop de tentatives Face ID échouées. Veuillez vous reconnecter.'
            }, status=429)

        users_with_face = Utilisateur.objects.filter(
            pk=pending_user_id,
            statut='actif',
            is_active=True,
            face_configured=True,
        )
    else:
        users_with_face = Utilisateur.objects.filter(
            statut='actif',
            is_active=True,
            face_configured=True,
            premiere_connexion=False
        )

    matched_user, score, message = authenticate_face(
        image_base64,
        users_with_face,
        threshold=0.72
    )

    if matched_user is None:
        if is_ato_challenge:
            request.session['ato_pending_attempts'] = int(request.session.get('ato_pending_attempts', 0)) + 1
            pending_u = Utilisateur.objects.filter(pk=pending_user_id).first()
            if pending_u:
                record_login_failure(pending_u.username)
            event_id = request.session.get('ato_pending_event_id')
            if event_id:
                EvenementSecurite.objects.filter(pk=event_id).update(statut=StatutEvenementSecurite.REFUSEE_FACEID)
        return JsonResponse({
            'success': False,
            'error': message
        })

    remember_ato = request.session.get('ato_pending_remember', False)
    pending_ctx = request.session.get('ato_pending_context')
    pending_event_id = request.session.get('ato_pending_event_id')
    if is_ato_challenge:
        for k in list(request.session.keys()):
            if k.startswith('ato_pending_'):
                request.session.pop(k, None)
        if pending_ctx:
            record_login_success(matched_user, pending_ctx)
        if pending_event_id:
            EvenementSecurite.objects.filter(pk=pending_event_id).update(statut=StatutEvenementSecurite.VALIDEE_FACEID)

    auth_login(request, matched_user)
    if is_ato_challenge:
        request.session.set_expiry(86400 if remember_ato else 0)

    redirect_url = (
        reverse('premiere_connexion')
        if matched_user.premiere_connexion
        else (reverse('dashboard') if matched_user.role == 'admin' else reverse('espace'))
    )

    return JsonResponse({
        'success': True,
        'username': matched_user.username,
        'role': matched_user.get_role_display(),
        'redirect_url': redirect_url
    })

class BeeFlowLoginView(DjangoLoginView):
    template_name = 'registration/login.html'
    authentication_form = BeeFlowAuthenticationForm

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect('dispatch_connexion')
        pending_id = request.session.get('ato_pending_user_id')
        event_id = request.session.get('ato_pending_event_id')
        if pending_id and event_id:
            ev = EvenementSecurite.objects.filter(pk=event_id).first()
            if ev and ev.statut == StatutEvenementSecurite.AUTORISEE_ADMIN:
                user = Utilisateur.objects.filter(pk=pending_id, statut='actif', is_active=True).first()
                remember_ato = request.session.get('ato_pending_remember', False)
                pending_ctx = request.session.get('ato_pending_context')
                for k in list(request.session.keys()):
                    if k.startswith('ato_pending_'):
                        request.session.pop(k, None)
                if user:
                    if pending_ctx:
                        record_login_success(user, pending_ctx)
                    auth_login(request, user)
                    request.session.set_expiry(86400 if remember_ato else 0)
                    return redirect('dispatch_connexion')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pending_id = self.request.session.get('ato_pending_user_id')
        expires_at = self.request.session.get('ato_pending_expires_at', 0)
        ato_active = bool(pending_id and timezone.now().timestamp() <= expires_at)
        if pending_id and not ato_active:
            for k in list(self.request.session.keys()):
                if k.startswith('ato_pending_'):
                    self.request.session.pop(k, None)
        context['ato_challenge'] = ato_active
        return context

    def form_valid(self, form):
        user = form.get_user()
        ato_result = evaluate_login(user, self.request)
        ctx = ato_result["context"]
        ip_h = hash_ip(ctx.get("ip", ""))

        if AppareilBloque.objects.filter(
            ip_hash=ip_h,
            navigateur=ctx.get("browser", ""),
            os=ctx.get("os", ""),
            appareil=ctx.get("device", ""),
        ).exists():
            EvenementSecurite.objects.create(
                utilisateur=user,
                nom_utilisateur=user.username,
                statut=StatutEvenementSecurite.APPAREIL_BLOQUE,
                score=ato_result["score"],
                seuil=ato_result["threshold"],
                ip_hash=ip_h,
                navigateur=ctx.get("browser", ""),
                os=ctx.get("os", ""),
                appareil=ctx.get("device", ""),
                pays=ctx.get("pays_display", ""),
                emplacement=ctx.get("emplacement_display", ""),
                details_features=ato_result.get("features", {}),
            )
            messages.error(
                self.request,
                "Cet appareil est bloqué par l'administrateur."
            )
            return redirect('login')

        if ato_result["is_suspicious"]:
            if user.face_configured:
                ev = EvenementSecurite.objects.create(
                    utilisateur=user,
                    nom_utilisateur=user.username,
                    statut=StatutEvenementSecurite.EN_ATTENTE_FACEID,
                    score=ato_result["score"],
                    seuil=ato_result["threshold"],
                    ip_hash=hash_ip(ctx.get("ip", "")),
                    navigateur=ctx.get("browser", ""),
                    os=ctx.get("os", ""),
                    appareil=ctx.get("device", ""),
                    pays=ctx.get("pays_display", ""),
                    emplacement=ctx.get("emplacement_display", ""),
                    details_features=ato_result.get("features", {}),
                )
                self.request.session['ato_pending_user_id'] = user.pk
                self.request.session['ato_pending_event_id'] = ev.pk
                self.request.session['ato_pending_remember'] = bool(self.request.POST.get('remember'))
                self.request.session['ato_pending_expires_at'] = timezone.now().timestamp() + 300
                self.request.session['ato_pending_attempts'] = 0
                self.request.session['ato_pending_context'] = ctx
                messages.error(
                    self.request,
                    "Connexion inhabituelle détectée. Veuillez confirmer votre identité via Face ID."
                )
                return redirect('login')
            elif not user.premiere_connexion:
                EvenementSecurite.objects.create(
                    utilisateur=user,
                    nom_utilisateur=user.username,
                    statut=StatutEvenementSecurite.REFUSEE_SANS_FACEID,
                    score=ato_result["score"],
                    seuil=ato_result["threshold"],
                    ip_hash=hash_ip(ctx.get("ip", "")),
                    navigateur=ctx.get("browser", ""),
                    os=ctx.get("os", ""),
                    appareil=ctx.get("device", ""),
                    pays=ctx.get("pays_display", ""),
                    emplacement=ctx.get("emplacement_display", ""),
                    details_features=ato_result.get("features", {}),
                )
                messages.error(
                    self.request,
                    "Connexion suspecte détectée et Face ID non configuré. Contactez l'administrateur."
                )
                return redirect('login')

        EvenementSecurite.objects.create(
            utilisateur=user,
            nom_utilisateur=user.username,
            statut=StatutEvenementSecurite.NORMAL,
            score=ato_result["score"],
            seuil=ato_result["threshold"],
            ip_hash=hash_ip(ctx.get("ip", "")),
            navigateur=ctx.get("browser", ""),
            os=ctx.get("os", ""),
            appareil=ctx.get("device", ""),
            pays=ctx.get("pays_display", ""),
            emplacement=ctx.get("emplacement_display", ""),
            details_features=ato_result.get("features", {}),
        )
        record_login_success(user, ctx)
        if self.request.POST.get('remember'):
            self.request.session.set_expiry(86400)  # 24 heures
        else:
            self.request.session.set_expiry(0)  # expire à la fermeture du navigateur
        return super().form_valid(form)

    def form_invalid(self, form):
        username = self.request.POST.get('username', '').strip()
        record_login_failure(username)
        messages.error(
            self.request,
            "Nom d'utilisateur ou mot de passe incorrect."
        )
        return super().form_invalid(form)


class ModifierMonCompteView(LoginRequiredMixin, UpdateView):
    model = Utilisateur
    form_class = ModifierMonCompteForm
    def get_object(self, queryset=None):
        return self.request.user

    def get_success_url(self):
        return self.request.META.get('HTTP_REFERER', '/')

    def form_valid(self, form):
        form.save()

        messages.success(self.request,"Votre compte a été modifié avec succès.")
        return redirect(self.get_success_url())

    def form_invalid(self, form):
        for erreurs in form.errors.values():
            for erreur in erreurs:
                messages.error(self.request, erreur)
        return redirect(self.get_success_url())

class SupprimerMonCompteView(LoginRequiredMixin, DeleteView):
    model = Utilisateur
    def get_object(self, queryset=None):
        return self.request.user
    
    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        mot_de_passe = request.POST.get('password')
        # Vérifier le mot de passe actuel
        if not mot_de_passe or not self.object.check_password(mot_de_passe):
            messages.error(request,"Le mot de passe saisi est incorrect.")
            return redirect(request.META.get('HTTP_REFERER', '/'))

        # Supprimer le compte
        auth_logout(request)
        self.object.delete()
        messages.success(request,"Votre compte a été supprimé avec succès.")
        return redirect('accueil')
