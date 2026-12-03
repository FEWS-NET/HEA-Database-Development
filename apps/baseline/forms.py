from dal import autocomplete
from django import forms
from django.contrib.gis.gdal import DataSource, GDALException
from django.contrib.gis.geos import GEOSException, MultiPolygon, Polygon
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from baseline.models import (
    Community,
    FoodPurchase,
    LivelihoodActivity,
    LivelihoodStrategy,
    LivelihoodZoneBaseline,
    MeatProduction,
    MilkProduction,
    OtherCashIncome,
    OtherPurchase,
    PaymentInKind,
    ReliefGiftOther,
    WealthGroup,
    WealthGroupCharacteristicValue,
)


class LivelihoodActivityForm(forms.ModelForm):
    class Meta:
        model = LivelihoodActivity
        exclude = [
            # "livelihood_strategy",
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "livelihood_strategy" in self.fields:
            self.fields["livelihood_strategy"].queryset = self.fields["livelihood_strategy"].queryset.select_related(
                "livelihood_zone_baseline",
                "season",
            )
        if "quantity_produced" in self.fields:
            self.fields["quantity_produced"].label = _("Produced")
        if "quantity_purchased" in self.fields:
            self.fields["quantity_purchased"].label = _("Purchased")
        if "quantity_sold" in self.fields:
            self.fields["quantity_sold"].label = _("Sold")
        if "quantity_consumed" in self.fields:
            self.fields["quantity_consumed"].label = _("Consumed")
        if "quantity_other_uses" in self.fields:
            self.fields["quantity_other_uses"].label = _("Other uses")
        if "percentage_kcals" in self.fields:
            self.fields["percentage_kcals"].label = _("Percentage")


class MilkProductionForm(LivelihoodActivityForm):
    class Meta:
        model = MilkProduction
        exclude = [
            # "livelihood_strategy",
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["quantity_butter_production"].label = _("Butter Production")


class FoodPurchaseForm(LivelihoodActivityForm):
    class Meta:
        model = FoodPurchase
        exclude = [
            # "livelihood_strategy",
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["unit_multiple"].label = _("Purchase size")


class ReliefGiftOtherForm(LivelihoodActivityForm):
    class Meta:
        model = ReliefGiftOther
        exclude = [
            # "livelihood_strategy",
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["unit_multiple"].label = _("Relief size")


class OtherPurchaseForm(LivelihoodActivityForm):
    class Meta:
        model = OtherPurchase
        exclude = [
            # "livelihood_strategy",
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["unit_multiple"].label = _("Purchase size")


class MeatProductionForm(LivelihoodActivityForm):
    class Meta:
        model = MeatProduction
        exclude = [
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }


class PaymentInKindForm(LivelihoodActivityForm):
    class Meta:
        model = PaymentInKind
        exclude = [
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }


class OtherCashIncomeForm(LivelihoodActivityForm):
    class Meta:
        model = OtherCashIncome
        exclude = [
            "livelihood_zone_baseline",
            "strategy_type",
        ]
        widgets = {
            "livelihood_strategy": autocomplete.ModelSelect2(url="livelihoodstrategy-autocomplete"),
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }


class WealthGroupCharacteristicValueForm(forms.ModelForm):
    class Meta:
        model = WealthGroupCharacteristicValue
        fields = "__all__"
        widgets = {
            "wealth_group": autocomplete.ModelSelect2(url="wealthgroup-autocomplete"),
        }


class WealthGroupForm(forms.ModelForm):
    class Meta:
        model = WealthGroup
        fields = "__all__"
        widgets = {
            "livelihood_zone_baseline": autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
            "community": autocomplete.ModelSelect2(url="community-autocomplete"),
        }


class LivelihoodStrategyForm(forms.ModelForm):
    class Meta:
        model = LivelihoodStrategy
        fields = "__all__"
        widgets = {
            "livelihood_zone_baseline": autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        }


class CommunityForm(forms.ModelForm):
    class Meta:
        model = Community
        fields = "__all__"
        widgets = {
            "livelihood_zone_baseline": autocomplete.ModelSelect2(url="livelihoodzonebaseline-autocomplete"),
        }


def parse_geojson_multipolygon(geojson_text: str) -> MultiPolygon:
    """
    Parse GeoJSON text into a valid MultiPolygon in EPSG:4326.

    GDAL reads the GeoJSON, including any legacy ``crs`` declaration, so geometries in another
    CRS are transformed to EPSG:4326. Z coordinates are dropped and multiple features are merged
    into a single MultiPolygon. A ValidationError is raised if the GeoJSON cannot be read, or does
    not contain a valid, non-empty polygon geometry.
    """
    # GDAL treats a string as a file path or URL unless it is inline JSON, so only accept JSON objects
    if not geojson_text.lstrip().startswith("{"):
        raise ValidationError(_("The file is not GeoJSON: it must contain a JSON object."))
    try:
        layer = DataSource(geojson_text)[0]
        polygons = []
        for geometry in layer.get_geoms():
            geometry.set_3d(False)
            if geometry.srid and geometry.srid != 4326:
                geometry.transform(4326)
            geometry = geometry.geos
            for polygon in geometry if isinstance(geometry, MultiPolygon) else [geometry]:
                if not isinstance(polygon, Polygon):
                    raise ValidationError(
                        _("GeoJSON must only contain Polygon or MultiPolygon geometries, not %(type)s."),
                        params={"type": polygon.geom_type},
                    )
                if not polygon.empty:
                    polygons.append(polygon)
        if not polygons:
            raise ValidationError(_("GeoJSON does not contain any polygons."))
        geography = MultiPolygon(polygons, srid=4326)
        if len(layer) > 1:
            # Separate features may overlap or share edges, so dissolve them into one shape
            geography = geography.unary_union
    except (GDALException, GEOSException) as e:
        raise ValidationError(_("Could not read the GeoJSON: %(error)s"), params={"error": e}) from e

    if isinstance(geography, Polygon):
        geography = MultiPolygon(geography, srid=4326)
    # Use valid_reason rather than valid, because valid also logs a GEOS_NOTICE warning
    valid_reason = geography.valid_reason
    if valid_reason != "Valid Geometry":
        raise ValidationError(_("GeoJSON geometry is not valid: %(reason)s"), params={"reason": valid_reason})
    return geography


class LivelihoodZoneBaselineForm(forms.ModelForm):
    """
    Admin form for Livelihood Zone Baselines that allows the geography to be set from a GeoJSON file.

    The geography is normally populated from FDW by the metadata pipeline, using the fnid in the
    Metadata sheet. Baselines whose zones are not in FDW can have their geography set by uploading
    a GeoJSON file, which replaces any existing geography.
    """

    geography_geojson_file = forms.FileField(
        required=False,
        label=_("Geography GeoJSON file"),
        help_text=_(
            "Upload a GeoJSON file (FeatureCollection, Feature, Polygon or MultiPolygon) to set the geography. "
            "This replaces any existing geography. Multiple features are merged into a single MultiPolygon."
        ),
        widget=forms.ClearableFileInput(attrs={"accept": ".geojson,.json,application/geo+json,application/json"}),
    )

    class Meta:
        model = LivelihoodZoneBaseline
        fields = "__all__"

    def clean(self) -> dict:
        """
        Convert the uploaded GeoJSON file into the geography for the baseline.

        The parsed geometry is set on both the cleaned data and the instance, because the
        ``geography`` field is only present in the form when the baseline already has a geography.
        """
        cleaned_data = super().clean()
        geojson_file = cleaned_data.get("geography_geojson_file")
        if geojson_file:
            try:
                geography = parse_geojson_multipolygon(geojson_file.read().decode("utf-8-sig"))
            except UnicodeDecodeError:
                self.add_error("geography_geojson_file", _("The GeoJSON file must be UTF-8 encoded text."))
            except ValidationError as e:
                self.add_error("geography_geojson_file", e)
            else:
                cleaned_data["geography"] = geography
                self.instance.geography = geography
        return cleaned_data
