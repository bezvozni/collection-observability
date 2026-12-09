"""The live scheme of a database page (Canvas panel): blocks, lines of text and animated arrows."""


FLOW_TEXT = "#e6e9ef"
FLOW_MUTED = "#a3abba"
TONES = {"grey": ("rgba(142, 154, 175, 0.10)", "#8e9aaf"), "blue": ("rgba(87, 148, 242, 0.13)", "#5794f2"),
         "purple": ("rgba(184, 119, 217, 0.13)", "#b877d9"), "green": ("rgba(115, 191, 105, 0.13)", "#73bf69")}
TRANSPARENT = {"color": {"fixed": "transparent"}}
NO_BORDER = {"color": {"fixed": "transparent"}, "width": 0}
STATE_COLORS = {"работает": "green", "идёт": "green", "на паузе": "orange", "техпауза": "orange", "пауза": "orange",
                "стоит": "red", "нет данных": "#8e8e8e"}


def place(left, top, width, height):
    """Placement in percent of the panel: the scheme scales with the screen."""
    return {"constraint": {"horizontal": "scale", "vertical": "scale"},
            "placement": {"left": left, "top": top, "right": round(100 - left - width, 2),
                          "bottom": round(100 - top - height, 2), "rotation": 0}}


def flow_text(name, box, text, size, color, field=None, color_field=None):
    """A line of the scheme: fixed text, or the value of one column of the scheme query."""
    kind, source = ("metric-value", {"mode": "field", "field": field, "fixed": ""}) if field else \
        ("text", {"mode": "fixed", "fixed": text})
    tint = {"fixed": color, **({"field": color_field} if color_field else {})}
    return {"type": kind, "name": name, "config": {"text": source, "color": tint, "size": size, "align": "center",
                                                   "valign": "middle"},
            "background": TRANSPARENT, "border": NO_BORDER, **place(*box)}


def flow_arrow(target, source_xy, target_xy):
    """An animated arrow along the data; its colour is the state of the flow (column `flow`)."""
    return {"source": {"x": source_xy[0], "y": source_xy[1]}, "target": {"x": target_xy[0], "y": target_xy[1]},
            "targetName": target, "path": "straight", "color": {"fixed": "#8e9aaf", "field": "flow"},
            "size": {"fixed": 2, "min": 1, "max": 10}, "direction": {"fixed": "forward"},
            "lineStyle": {"style": "dashed", "animate": True}}


def flow_node(name, box, tone, label, value=None, note=None, lines=(), value_color_field=None, arrows=()):
    """A block of the scheme: rounded box, label on top, a big value, a note under it (or several lines)."""
    left, top, width, height = box
    fill, edge = TONES[tone]
    out = [{"type": "rectangle", "name": name,
            "config": {"text": {"mode": "fixed", "fixed": ""}, "size": 14, "align": "center", "valign": "middle",
                       "color": {"fixed": FLOW_TEXT}},
            "background": {"color": {"fixed": fill}}, "border": {"color": {"fixed": edge}, "width": 2, "radius": 10},
            "connections": list(arrows), **place(*box)}]

    def part(a, b):
        return (left + 0.5, round(top + height * a, 2), width - 1, round(height * (b - a), 2))

    out.append(flow_text(f"{name}: подпись", part(0.04, 0.26), label, 15, FLOW_MUTED))
    if lines:
        for i, field in enumerate(lines):
            out.append(flow_text(f"{name}: строка {i + 1}", part(0.30 + 0.22 * i, 0.52 + 0.22 * i), None, 15,
                                 FLOW_TEXT, field=field))
        return out
    out.append(flow_text(f"{name}: значение", part(0.27, 0.63), None, 30, FLOW_TEXT, field=value,
                         color_field=value_color_field))
    out.append(flow_text(f"{name}: пояснение", part(0.64, 0.97), None, 13, FLOW_MUTED, field=note))
    return out


def next_arrow(target_name):
    return flow_arrow(target_name, (1, 0), (-1, 0))


def canvas_root(name, elements):
    return {"inlineEditing": False, "showAdvancedTypes": False, "panZoom": False, "zoomToContent": False,
            "infinitePan": False, "tooltip": {"mode": "none", "disableForOneClick": True},
            "root": {"name": name, "type": "frame", "elements": elements,
                     "background": TRANSPARENT, "border": NO_BORDER,
                     "constraint": {"horizontal": "left", "vertical": "top"},
                     "placement": {"left": 0, "top": 0, "width": 100, "height": 100, "rotation": 0}}}
