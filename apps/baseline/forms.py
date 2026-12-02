import json
import re

from dal import autocomplete
from django import forms
from django.conf import settings
from django.contrib.gis.geos import (
    GeometryCollection,
    GEOSException,
    GEOSGeometry,
    MultiPolygon,
    Polygon,
    WKBWriter,
)
from django.core.exceptions import ValidationError
from django.urls import reverse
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
from baseline.widgets import GeoJSONEditorWidget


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


GEOJSON_DEFAULT_SRID = 4326


def get_geojson_srid(geojson: dict) -> int:
    """
    Return the SRID declared by a GeoJSON object's legacy ``crs`` member.

    RFC 7946 GeoJSON is always WGS 84 (EPSG:4326), but older files, including those
    returned by FDW, may declare a named CRS such as ``EPSG:4326``,
    ``urn:ogc:def:crs:EPSG::32637`` or ``urn:ogc:def:crs:OGC:1.3:CRS84``.
    """
    crs_name = ((geojson.get("crs") or {}).get("properties") or {}).get("name")
    if not crs_name:
        return GEOJSON_DEFAULT_SRID
    if crs_name.upper().endswith("CRS84"):
        return GEOJSON_DEFAULT_SRID
    match = re.search(r"(\d+)$", crs_name)
    if not match:
        raise ValidationError(_("Unsupported GeoJSON CRS: %(crs)s"), params={"crs": crs_name})
    return int(match.group(1))


def get_geojson_geometries(geojson: dict) -> list[dict]:
    """
    Return the geometry objects contained in a GeoJSON FeatureCollection, Feature or Geometry.
    Features with a null geometry are skipped.
    """
    geojson_type = geojson.get("type")
    if geojson_type == "FeatureCollection":
        return [feature["geometry"] for feature in geojson.get("features") or [] if feature.get("geometry")]
    if geojson_type == "Feature":
        return [geojson["geometry"]] if geojson.get("geometry") else []
    if geojson_type in {"Polygon", "MultiPolygon", "GeometryCollection"}:
        return [geojson]
    raise ValidationError(
        _("GeoJSON must be a FeatureCollection, Feature, Polygon or MultiPolygon, not %(type)s."),
        params={"type": geojson_type},
    )


def parse_geojson_multipolygon(geojson_text: str) -> MultiPolygon:
    """
    Parse GeoJSON text into a valid, two-dimensional WGS 84 MultiPolygon.

    Multiple polygon features are merged into a single MultiPolygon, Z coordinates are
    dropped, and geometries in another CRS are transformed to EPSG:4326. A ValidationError
    is raised for malformed JSON, non-polygonal geometries or invalid geometries.
    """
    try:
        geojson = json.loads(geojson_text)
    except json.JSONDecodeError as e:
        raise ValidationError(_("Invalid JSON: %(error)s"), params={"error": e}) from e
    if not isinstance(geojson, dict):
        raise ValidationError(_("GeoJSON must be a JSON object."))

    srid = get_geojson_srid(geojson)
    geometry_dicts = get_geojson_geometries(geojson)
    if not geometry_dicts:
        raise ValidationError(_("GeoJSON does not contain any geometry."))

    polygons = []
    try:
        for geometry_dict in geometry_dicts:
            # GEOS assumes GeoJSON is EPSG:4326, so set the declared SRID after parsing
            geometry = GEOSGeometry(json.dumps(geometry_dict))
            geometry.srid = srid
            parts = geometry if isinstance(geometry, (GeometryCollection, MultiPolygon)) else [geometry]
            for part in parts:
                if not isinstance(part, Polygon):
                    raise ValidationError(
                        _("GeoJSON must only contain Polygon or MultiPolygon geometries, not %(type)s."),
                        params={"type": part.geom_type},
                    )
                polygons.append(part)
    except (GEOSException, ValueError, TypeError) as e:
        raise ValidationError(_("Invalid GeoJSON geometry: %(error)s"), params={"error": e}) from e

    try:
        geometry = MultiPolygon(polygons, srid=srid)
        if len(polygons) > 1 and len(geometry_dicts) > 1:
            # Separate features may overlap or share edges, so dissolve them into one valid shape.
            geometry = geometry.unary_union
        if geometry.hasz:
            # WKBWriter writes 2D output by default, which drops the Z coordinates
            geometry = GEOSGeometry(WKBWriter().write(geometry), srid=srid)
        if srid != GEOJSON_DEFAULT_SRID:
            geometry.transform(GEOJSON_DEFAULT_SRID)
    except GEOSException as e:
        raise ValidationError(_("Invalid GeoJSON geometry: %(error)s"), params={"error": e}) from e

    if isinstance(geometry, Polygon):
        geometry = MultiPolygon(geometry, srid=geometry.srid)
    if not isinstance(geometry, MultiPolygon):
        raise ValidationError(
            _("GeoJSON polygons could not be combined into a MultiPolygon (got %(type)s)."),
            params={"type": geometry.geom_type},
        )
    # Use valid_reason rather than valid, because valid also logs a GEOS_NOTICE warning
    valid_reason = geometry.valid_reason
    if valid_reason != "Valid Geometry":
        raise ValidationError(_("GeoJSON geometry is not valid: %(reason)s"), params={"reason": valid_reason})
    return geometry


class LivelihoodZoneBaselineForm(forms.ModelForm):
    """
    Admin form for Livelihood Zone Baselines that allows the geography to be set from GeoJSON.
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
    geography_geojson = forms.CharField(
        required=False,
        label=_("Geography GeoJSON"),
        help_text=_(
            "Alternatively, paste or edit GeoJSON here. Use Load current geography to edit the existing "
            "geography; it is only saved if it is changed. Clear the editor to keep the current geography."
        ),
        widget=GeoJSONEditorWidget(file_input_name="geography_geojson_file"),
    )

    remove_geography = forms.BooleanField(
        required=False,
        label=_("Remove geography"),
        help_text=_(
            "Tick to remove the geography from this baseline when it is saved. If the Metadata sheet has an fnid "
            "for this baseline, the next run of the FDW geography job will add it again."
        ),
    )

    class Meta:
        model = LivelihoodZoneBaseline
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        """
        Configure the GeoJSON editor and accept editor text that was submitted as a file.
        """
        super().__init__(*args, **kwargs)
        if self.is_bound:
            editor_file = self.files.get("geography_geojson_file")
            if editor_file and editor_file.name == GeoJSONEditorWidget.EDITOR_FILE_NAME:
                try:
                    editor_text = editor_file.read().decode("utf-8-sig")
                except UnicodeDecodeError:
                    editor_text = None
                if editor_text is not None and not (self.data.get("geography_geojson") or "").strip():
                    self.data = self.data.copy()
                    self.data["geography_geojson"] = editor_text
                    self.files = self.files.copy()
                    del self.files["geography_geojson_file"]
                else:
                    editor_file.seek(0)

        widget = self.fields["geography_geojson"].widget
        if settings.DATA_UPLOAD_MAX_MEMORY_SIZE is not None:
            # Used by the editor's JavaScript if it cannot submit the text as a file
            widget.attrs["data-max-request-bytes"] = str(settings.DATA_UPLOAD_MAX_MEMORY_SIZE)
        if self.instance.pk and self.instance.geography:
            # Used by the editor's JavaScript to disable the GeoJSON inputs while removal is ticked.
            # The admin only shows the remove option when the baseline has a geography.
            widget.attrs["data-remove-input-name"] = "remove_geography"
            widget.attrs["data-current-url"] = reverse(
                "admin:baseline_livelihoodzonebaseline_geography", args=[self.instance.pk]
            )

    def clean(self) -> dict:
        """
        Convert the uploaded or pasted GeoJSON into the geography for the baseline, or remove it.
        """
        cleaned_data = super().clean()
        geojson_file = cleaned_data.get("geography_geojson_file")
        geojson_text = (cleaned_data.get("geography_geojson") or "").strip()

        if geojson_file and geojson_text:
            raise ValidationError(_("Provide either a GeoJSON file or GeoJSON text, not both."))

        if cleaned_data.get("remove_geography"):
            if geojson_file or geojson_text:
                self.add_error(
                    "remove_geography",
                    _("Either remove the geography or provide new GeoJSON, not both."),
                )
                return cleaned_data
            cleaned_data["geography"] = None
            self.instance.geography = None
            return cleaned_data

        if geojson_file:
            try:
                geojson_text = geojson_file.read().decode("utf-8-sig")
            except UnicodeDecodeError:
                self.add_error("geography_geojson_file", _("The GeoJSON file must be UTF-8 encoded text."))
                return cleaned_data
            field_name = "geography_geojson_file"
        else:
            field_name = "geography_geojson"

        if geojson_text:
            try:
                geography = parse_geojson_multipolygon(geojson_text)
            except ValidationError as e:
                self.add_error(field_name, e)
                return cleaned_data
            cleaned_data["geography"] = geography
            self.instance.geography = geography

        return cleaned_data
