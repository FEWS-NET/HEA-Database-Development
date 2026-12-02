from django import forms
from django.contrib.gis.forms import OSMWidget


class ReadOnlyOSMWidget(OSMWidget):
    """
    An OSMWidget that displays a geometry without allowing it to be edited or submitted.
    """

    template_name = "baseline/widgets/readonly_openlayers_osm.html"

    def get_context(self, name, value, attrs):
        """
        Render the map as usual, but with a blank textarea name so the value is not submitted.
        """
        context = super().get_context(name, value, attrs)
        context["name"] = ""
        return context


class GeoJSONEditorWidget(forms.Textarea):
    """
    A textarea for editing GeoJSON, with formatting tools, validation feedback and a preview map.
    """

    template_name = "baseline/widgets/geojson_editor.html"
    # The file name used by the editor's JavaScript when it submits the text as a file
    EDITOR_FILE_NAME = "geography-editor.geojson"

    def __init__(self, attrs=None, file_input_name: str = ""):
        """
        Create the widget, recording the name of the file input used to submit the text.
        """
        default_attrs = {"rows": 16, "cols": 100, "spellcheck": "false", "autocomplete": "off"}
        super().__init__(attrs={**default_attrs, **(attrs or {})})
        self.file_input_name = file_input_name

    def get_context(self, name, value, attrs):
        """
        Add the attributes used by the editor's JavaScript.
        """
        context = super().get_context(name, value, attrs)
        context["widget"]["attrs"].setdefault("data-file-input-name", self.file_input_name)
        context["widget"]["attrs"].setdefault("data-editor-file-name", self.EDITOR_FILE_NAME)
        context["current_url"] = self.attrs.get("data-current-url", "")
        return context

    @property
    def media(self):
        """
        Include OpenLayers, for the preview map, and the editor's own JavaScript and CSS.
        """
        return OSMWidget().media + forms.Media(
            css={"all": ["baseline/css/geojson_editor.css"]},
            js=["baseline/js/geojson_editor.js"],
        )
