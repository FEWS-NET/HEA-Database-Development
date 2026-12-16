from django import template
from django.apps import apps
from django.contrib import admin

register = template.Library()


@register.filter
def get_item(dictionary, key):
    return dictionary.get(key)


@register.simple_tag(takes_context=True)
def get_dashboard_stats(context):
    """
    Return key record counts for the admin dashboard stats.

    The counts use the same publication filter as the Admin, so staff users only count the data in
    published baselines.
    """
    try:
        request = context["request"]
        LivelihoodZoneBaseline = apps.get_model("baseline", "LivelihoodZoneBaseline")
        WealthGroupCharacteristicValue = apps.get_model("baseline", "WealthGroupCharacteristicValue")
        LivelihoodActivity = apps.get_model("baseline", "LivelihoodActivity")

        def visible(model, queryset=None):
            """
            Return the queryset for the model, without rows the user cannot see in the model's admin.
            """
            queryset = model.objects.all() if queryset is None else queryset
            return admin.site.get_model_admin(model).filter_visible(request.user, queryset)

        activities = LivelihoodActivity.objects
        return {
            "baselines": f"{visible(LivelihoodZoneBaseline).count():,}",
            "wealth_characteristic_values": f"{visible(WealthGroupCharacteristicValue).count():,}",
            "community_activities": (
                f"{visible(LivelihoodActivity, activities.filter(wealth_group__community__isnull=False)).count():,}"
            ),
            "baseline_activities": (
                f"{visible(LivelihoodActivity, activities.filter(wealth_group__community__isnull=True)).count():,}"
            ),
        }
    except Exception:
        return {}
