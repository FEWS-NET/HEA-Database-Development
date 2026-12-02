/*
 * GeoJSON editor for the Livelihood Zone Baseline admin.
 *
 * - Load the current geography on demand, format or compact the JSON, and clear it.
 * - Validate the JSON as it is edited and preview the polygons on a map.
 * - On submit, send the text as a file upload, because uploaded files do not count towards
 *   Django's DATA_UPLOAD_MAX_MEMORY_SIZE. Unchanged loaded geography is not submitted at all.
 *
 * The server remains authoritative: it validates the geometry, merges features and transforms
 * other coordinate reference systems to EPSG:4326.
 */
(function () {
  "use strict";

  var FORMAT_MAX_BYTES = 5 * 1024 * 1024; // Only pretty-print loaded geography below this size
  var POLYGON_TYPES = ["Polygon", "MultiPolygon"];

  function formatBytes(bytes) {
    if (bytes < 1024) {
      return bytes + " bytes";
    }
    if (bytes < 1024 * 1024) {
      return (bytes / 1024).toFixed(1) + " KB";
    }
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
  }

  function byteLength(text) {
    return new TextEncoder().encode(text).length;
  }

  function canonical(text) {
    try {
      return JSON.stringify(JSON.parse(text));
    } catch (e) {
      return text.trim();
    }
  }

  function collectGeometries(geojson) {
    if (!geojson || typeof geojson !== "object") {
      return [];
    }
    if (geojson.type === "FeatureCollection") {
      if (!Array.isArray(geojson.features)) {
        throw new Error('FeatureCollection must have a "features" array');
      }
      return geojson.features.map(function (f) {
        if (!f || typeof f !== "object") {
          throw new Error("each feature must be an object");
        }
        return f.geometry;
      }).filter(Boolean);
    }
    if (geojson.type === "Feature") {
      return geojson.geometry ? [geojson.geometry] : [];
    }
    if (geojson.type === "GeometryCollection") {
      if (!Array.isArray(geojson.geometries)) {
        throw new Error('GeometryCollection must have a "geometries" array');
      }
      return geojson.geometries;
    }
    return [geojson];
  }

  function describe(geojson) {
    var geometries = collectGeometries(geojson);
    var types = {};
    var polygons = 0;
    geometries.forEach(function (g) {
      if (!g || typeof g !== "object" || typeof g.type !== "string") {
        throw new Error('each geometry must be an object with a "type"');
      }
      types[g.type] = (types[g.type] || 0) + 1;
      if (g.type === "Polygon") {
        polygons += 1;
      } else if (g.type === "MultiPolygon") {
        polygons += (g.coordinates || []).length;
      }
    });
    var invalidTypes = Object.keys(types).filter(function (t) { return POLYGON_TYPES.indexOf(t) === -1; });
    var features = geojson.type === "FeatureCollection" ? geojson.features.length : null;
    return { geometries: geometries, types: types, polygons: polygons, invalidTypes: invalidTypes, features: features };
  }

  function GeoJSONEditor(container) {
    this.container = container;
    this.textarea = container.querySelector("textarea");
    this.status = container.querySelector(".geojson-editor-status");
    this.previewNode = container.querySelector(".geojson-editor-preview");
    this.form = this.textarea.form;
    this.currentUrl = this.textarea.dataset.currentUrl || "";
    this.maxRequestBytes = parseInt(this.textarea.dataset.maxRequestBytes || "0", 10);
    this.fileInput = this.form && this.form.querySelector(
      'input[type="file"][name="' + this.textarea.dataset.fileInputName + '"]'
    );
    this.removeInput = this.form && this.textarea.dataset.removeInputName && this.form.querySelector(
      'input[type="checkbox"][name="' + this.textarea.dataset.removeInputName + '"]'
    );
    this.loadedValue = null;
    this.map = null;
    this.vectorSource = null;
    this.timer = null;
    this.bind();
    this.validate();
  }

  GeoJSONEditor.prototype.bind = function () {
    var self = this;
    this.container.querySelectorAll("button[data-action]").forEach(function (button) {
      button.addEventListener("click", function () {
        self[button.dataset.action](button);
      });
    });
    this.textarea.addEventListener("input", function () {
      clearTimeout(self.timer);
      self.timer = setTimeout(function () { self.validate(); }, 400);
    });
    this.textarea.addEventListener("keydown", function (event) {
      // Insert two spaces rather than moving focus when Tab is pressed
      if (event.key === "Tab" && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
        event.preventDefault();
        var start = self.textarea.selectionStart;
        self.textarea.setRangeText("  ", start, self.textarea.selectionEnd, "end");
      }
    });
    if (this.form) {
      this.form.addEventListener("submit", function (event) { self.onSubmit(event); });
    }
    if (this.removeInput) {
      this.removeInput.addEventListener("change", function () { self.toggleRemove(); });
      this.toggleRemove();
    }
  };

  GeoJSONEditor.prototype.isRemoving = function () {
    return Boolean(this.removeInput && this.removeInput.checked);
  };

  GeoJSONEditor.prototype.toggleRemove = function () {
    // While removal is ticked, disable the GeoJSON inputs so they are not submitted
    var removing = this.isRemoving();
    this.textarea.disabled = removing;
    this.container.querySelectorAll("button[data-action]").forEach(function (button) {
      button.disabled = removing;
    });
    if (this.fileInput) {
      this.fileInput.disabled = removing;
    }
    if (removing) {
      this.setStatus("The geography will be removed when the baseline is saved.", "warning");
      this.hidePreview();
    } else {
      this.validate();
    }
  };

  GeoJSONEditor.prototype.setStatus = function (message, level) {
    this.status.textContent = message;
    this.status.classList.remove("is-valid", "is-warning", "is-error");
    if (level) {
      this.status.classList.add("is-" + level);
    }
  };

  GeoJSONEditor.prototype.parse = function () {
    var text = this.textarea.value.trim();
    if (!text) {
      return { empty: true };
    }
    try {
      return { geojson: JSON.parse(text), text: text };
    } catch (e) {
      return { error: e.message };
    }
  };

  GeoJSONEditor.prototype.validate = function () {
    var result = this.parse();
    if (result.empty) {
      this.setStatus(
        this.currentUrl
          ? "Empty: the current geography is kept. Load it to edit it, or paste new GeoJSON to replace it."
          : "Empty: paste GeoJSON, or upload a file, to set the geography."
      );
      this.hidePreview();
      return;
    }
    if (result.error) {
      this.setStatus("Invalid JSON: " + result.error, "error");
      this.hidePreview();
      return;
    }
    var info;
    try {
      if (!result.geojson || typeof result.geojson !== "object" || Array.isArray(result.geojson)) {
        throw new Error("GeoJSON must be a JSON object");
      }
      info = describe(result.geojson);
    } catch (e) {
      this.setStatus("Invalid GeoJSON structure: " + e.message, "error");
      this.hidePreview();
      return;
    }
    var size = formatBytes(byteLength(result.text));
    var parts = [result.geojson.type || "Unknown type"];
    if (info.features !== null) {
      parts.push(info.features + (info.features === 1 ? " feature" : " features"));
    }
    parts.push(info.polygons + (info.polygons === 1 ? " polygon" : " polygons"));
    parts.push(size);
    if (!info.geometries.length) {
      this.setStatus("No geometry found (" + parts.join(" · ") + ")", "error");
      this.hidePreview();
      return;
    }
    if (info.invalidTypes.length) {
      this.setStatus(
        "Only Polygon and MultiPolygon geometries are allowed, found " + info.invalidTypes.join(", ") +
          " (" + parts.join(" · ") + ")",
        "error"
      );
    } else if (this.loadedValue !== null && canonical(result.text) === this.loadedValue) {
      this.setStatus("Current geography, unchanged (" + parts.join(" · ") + ")", "valid");
    } else {
      this.setStatus("Valid GeoJSON, will replace the geography on save (" + parts.join(" · ") + ")", "valid");
    }
    this.preview(result.geojson);
  };

  GeoJSONEditor.prototype.hidePreview = function () {
    if (this.vectorSource) {
      this.vectorSource.clear();
    }
    this.previewNode.hidden = true;
  };

  GeoJSONEditor.prototype.preview = function (geojson) {
    if (typeof ol === "undefined") {
      return;
    }
    var features;
    try {
      features = new ol.format.GeoJSON().readFeatures(geojson, { featureProjection: "EPSG:3857" });
    } catch (e) {
      // For example, a legacy crs that OpenLayers does not know. The server still transforms it on save.
      this.hidePreview();
      this.setStatus(this.status.textContent + " (preview unavailable: " + e.message + ")", "warning");
      return;
    }
    this.previewNode.hidden = false;
    if (!this.map) {
      this.vectorSource = new ol.source.Vector();
      this.map = new ol.Map({
        target: this.previewNode,
        layers: [
          new ol.layer.Tile({ source: new ol.source.OSM() }),
          new ol.layer.Vector({
            source: this.vectorSource,
            style: new ol.style.Style({
              stroke: new ol.style.Stroke({ color: "#1565c0", width: 2 }),
              fill: new ol.style.Fill({ color: "rgba(21, 101, 192, 0.15)" }),
            }),
          }),
        ],
        view: new ol.View({ center: [0, 0], zoom: 2 }),
      });
    } else {
      this.map.updateSize();
    }
    this.vectorSource.clear();
    this.vectorSource.addFeatures(features);
    var extent = this.vectorSource.getExtent();
    if (features.length && isFinite(extent[0])) {
      this.map.getView().fit(extent, { padding: [20, 20, 20, 20], maxZoom: 14 });
    }
  };

  GeoJSONEditor.prototype.load = function (button) {
    var self = this;
    if (this.textarea.value.trim() && !window.confirm("Replace the editor content with the current geography?")) {
      return;
    }
    button.disabled = true;
    this.setStatus("Loading current geography…");
    fetch(this.currentUrl, { credentials: "same-origin", headers: { Accept: "application/geo+json" } })
      .then(function (response) {
        if (!response.ok) {
          throw new Error(response.status + " " + response.statusText);
        }
        return response.text();
      })
      .then(function (text) {
        var value = byteLength(text) <= FORMAT_MAX_BYTES ? JSON.stringify(JSON.parse(text), null, 2) : text;
        self.textarea.value = value;
        self.loadedValue = canonical(value);
        self.validate();
      })
      .catch(function (error) {
        self.setStatus("Could not load the current geography: " + error.message, "error");
      })
      .finally(function () {
        button.disabled = false;
      });
  };

  GeoJSONEditor.prototype.format = function () {
    var result = this.parse();
    if (result.geojson) {
      this.textarea.value = JSON.stringify(result.geojson, null, 2);
    }
    this.validate();
  };

  GeoJSONEditor.prototype.compact = function () {
    var result = this.parse();
    if (result.geojson) {
      this.textarea.value = JSON.stringify(result.geojson);
    }
    this.validate();
  };

  GeoJSONEditor.prototype.clear = function () {
    this.textarea.value = "";
    this.validate();
  };

  GeoJSONEditor.prototype.showSubmitError = function (event, message) {
    event.preventDefault();
    event.stopImmediatePropagation();
    this.setStatus(message, "error");
    var details = this.container.closest("details");
    if (details) {
      details.open = true;
    }
    this.textarea.scrollIntoView({ block: "center" });
  };

  GeoJSONEditor.prototype.onSubmit = function (event) {
    if (this.isRemoving()) {
      if (!window.confirm("Remove the geography from this baseline?")) {
        event.preventDefault();
        event.stopImmediatePropagation();
      }
      return;
    }
    var text = this.textarea.value.trim();
    var name = this.textarea.name;
    if (!text) {
      return;
    }
    if (this.loadedValue !== null && canonical(text) === this.loadedValue) {
      // The loaded geography has not been edited, so do not resubmit it
      this.textarea.removeAttribute("name");
      this.restoreNameAfterSubmit(name);
      return;
    }
    if (this.fileInput && this.fileInput.files.length) {
      this.showSubmitError(event, "Provide either a GeoJSON file or GeoJSON text, not both. Clear one of them.");
      return;
    }
    if (this.fileInput && typeof DataTransfer !== "undefined") {
      try {
        var transfer = new DataTransfer();
        transfer.items.add(
          new File([text], this.textarea.dataset.editorFileName, { type: "application/geo+json" })
        );
        this.fileInput.files = transfer.files;
        this.textarea.removeAttribute("name");
        this.restoreNameAfterSubmit(name);
        return;
      } catch (e) {
        // Fall through and submit the text as a normal form field
      }
    }
    if (this.maxRequestBytes && byteLength(text) > this.maxRequestBytes) {
      this.showSubmitError(
        event,
        "The GeoJSON is too large (" + formatBytes(byteLength(text)) + "; the limit for text is " +
          formatBytes(this.maxRequestBytes) + "). Save it as a .geojson file and use the file upload instead."
      );
    }
  };

  GeoJSONEditor.prototype.restoreNameAfterSubmit = function (name) {
    // If another handler cancels the submit, or the page is restored from the back/forward cache,
    // put the field back the way it was.
    var self = this;
    setTimeout(function () {
      self.textarea.name = name;
      if (self.fileInput && self.fileInput.files.length && self.fileInput.files[0].name === self.textarea.dataset.editorFileName) {
        self.fileInput.value = "";
      }
    }, 0);
  };

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".geojson-editor").forEach(function (container) {
      new GeoJSONEditor(container);
    });
  });
})();
