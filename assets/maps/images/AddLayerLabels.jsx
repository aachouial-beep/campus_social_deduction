#target photoshop

(function () {
    if (!app.documents.length) {
        alert("افتح ملف فوتوشوب أولاً.");
        return;
    }

    var doc = app.activeDocument;
    app.preferences.rulerUnits = Units.PIXELS;

    doc.suspendHistory("Add Labels From Layer Names", "main()");

    function main() {
        var labelsGroup;
        try {
            labelsGroup = doc.layerSets.getByName("Labels");
        } catch (e) {
            labelsGroup = doc.layerSets.add();
            labelsGroup.name = "Labels";
        }

        for (var i = 0; i < doc.layers.length; i++) {
            var layer = doc.layers[i];
            if (layer === labelsGroup || !layer.visible) continue;

            // تجاهل طبقات النصوص الموجودة مسبقاً
            if (layer.kind === LayerKind.TEXT) continue;

            var bounds = layer.bounds; // [left, top, right, bottom]
            var left = bounds[0].as("px");
            var top = bounds[1].as("px");
            var width = bounds[2].as("px") - left;

            if (width <= 0) continue;

            var textLayer = labelsGroup.artLayers.add();
            textLayer.kind = LayerKind.TEXT;
            textLayer.name = "Label - " + layer.name;

            var textItem = textLayer.textItem;
            textItem.contents = layer.name;
            textItem.size = Math.max(18, Math.round(width * 0.04));
            textItem.justification = Justification.LEFT;

            var color = new SolidColor();
            color.rgb.red = 255;
            color.rgb.green = 255;
            color.rgb.blue = 255;
            textItem.color = color;

            // وضع النص أعلى يسار الصورة مع هامش بسيط
            textItem.position = [left + 16, top + textItem.size.as("px") + 16];
        }
    }
})();