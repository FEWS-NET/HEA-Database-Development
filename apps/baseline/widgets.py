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
