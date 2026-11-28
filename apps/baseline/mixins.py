from django.contrib.auth.models import AnonymousUser
from django.db.models import QuerySet

from .models import LivelihoodZoneBaseline

VIEW_UNPUBLISHED_PERMISSION = "baseline.view_unpublished_livelihoodzonebaseline"


class VisibleBaselineMixin:
    """
    Restrict get_queryset to rows whose baseline the current user may see.

    A user may see the published baselines, plus any unpublished ones granted
    by the `baseline.view_unpublished_livelihoodzonebaseline` permission or through a preview group. See
    `LivelihoodZoneBaselineQuerySet.for_user`.
    """

    baseline_lookup: str = "livelihood_zone_baseline"

    def filter_visible(self, user, queryset: QuerySet) -> QuerySet:
        """
        Remove rows that belong to baselines the user may not see.
        """
        if user.has_perm(VIEW_UNPUBLISHED_PERMISSION):
            return queryset
        return queryset.filter(**{f"{self.baseline_lookup}__in": LivelihoodZoneBaseline.objects.for_user(user)})

    def get_queryset(self, *args) -> QuerySet:
        """
        Return the queryset without rows that belong to baselines the user may not see.

        ModelAdmin passes the request as an argument, while DRF viewsets use `self.request`.
        """
        request = args[0] if args else self.request
        # drf-spectacular schema generation can call get_queryset without an authenticated request
        user = getattr(request, "user", None) or AnonymousUser()
        return self.filter_visible(user, super().get_queryset(*args))


class VisibleBaselineAdminMixin(VisibleBaselineMixin):
    """
    VisibleBaselineMixin for ModelAdmins and InlineModelAdmins.

    It also limits foreign key choices to the instances the user may see, when the related model's admin uses
    VisibleBaselineMixin, so that hidden baselines do not appear in drop-downs either.
    """

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Remove instances that belong to baselines the user may not see from foreign key choices.
        """
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        related_model = db_field.remote_field.model
        if formfield is not None and self.admin_site.is_registered(related_model):
            related_admin = self.admin_site.get_model_admin(related_model)
            if isinstance(related_admin, VisibleBaselineMixin):
                formfield.queryset = related_admin.filter_visible(request.user, formfield.queryset)
        return formfield
