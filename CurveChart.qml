pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A fan's CoolerControl curves, duty against 20-100 °C, after the fork's CurveGraph: a CPU-driven curve in the
// text colour and a GPU-driven one in the warning colour, as in TEMPERATURE, each with a dot where its sensor is
// now. Editable, its points are handles: drag one, and a point dragged past its neighbours pushes them (Curve.js).
Canvas {
  id: chart
  // The bar widget that owns this (Panel.qml): its state, settings, strings and actions.
  required property var widget
  readonly property var strings: widget.tr
  property var graphs: []
  property var offset: null
  property real grow: 1
  property bool editable: false
  property int cursorGraph: -1
  property int cursorPoint: -1
  signal pointMoved(int graph, int point, real temp, real duty)
  signal pointPicked(int graph, int point)
  readonly property real lo: 20
  readonly property real hi: 100
  property int dragGraph: -1
  property int dragPoint: -1
  readonly property int tipGraph: dragGraph >= 0 ? dragGraph : cursorGraph
  readonly property int tipPoint: dragGraph >= 0 ? dragPoint : cursorPoint
  function px(t) { return (Math.max(lo, Math.min(hi, t)) - lo) / (hi - lo) * width }
  function py(d) { return height - 2 - Math.max(0, Math.min(100, d)) / 100 * (height - 4) }
  function interp(points, t) {   // engine.py interp: linear, clamped at both ends
    if (t <= points[0][0]) return points[0][1]
    for (let i = 1; i < points.length; i++)
      if (t <= points[i][0]) {
        const a = points[i - 1], b = points[i]
        return b[0] > a[0] ? a[1] + (b[1] - a[1]) * (t - a[0]) / (b[0] - a[0]) : b[1]
      }
    return points[points.length - 1][1]
  }
  function temp(source) {
    if (!chart.widget.service) return null
    return source === "cpu" ? chart.widget.service.cpu : source === "gpu" ? chart.widget.service.gpu : null
  }
  function pointAt(x, y) {
    let best = null, bestD = Style.space(12)
    for (let g = 0; g < graphs.length; g++)
      for (let p = 0; p < graphs[g].points.length; p++) {
        const pt = graphs[g].points[p], d = Math.hypot(x - px(pt[0]), y - py(pt[1]))
        if (d <= bestD) { best = [g, p]; bestD = d }
      }
    return best
  }
  onGraphsChanged: requestPaint()
  onGrowChanged: requestPaint()
  onWidthChanged: requestPaint()
  onEditableChanged: requestPaint()
  onTipPointChanged: requestPaint()
  onTipGraphChanged: requestPaint()
  onPaint: {
    const ctx = getContext("2d")
    ctx.clearRect(0, 0, width, height)
    ctx.fillStyle = Qt.rgba(chart.widget.popupText.r, chart.widget.popupText.g, chart.widget.popupText.b, 0.06)
    ctx.fillRect(0, 0, width, height)
    ctx.strokeStyle = Qt.rgba(chart.widget.popupText.r, chart.widget.popupText.g, chart.widget.popupText.b, 0.14)
    ctx.lineWidth = 1
    for (const d of [25, 50, 75]) {
      const y = Math.round(chart.py(d)) + 0.5
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(chart.width, y); ctx.stroke()
    }
    for (let gi = 0; gi < chart.graphs.length; gi++) {
      const g = chart.graphs[gi]
      const col = g.source === "gpu" ? Commons.Color.warning : chart.widget.popupText
      const pts = g.points
      ctx.strokeStyle = col
      ctx.lineWidth = 1.6
      ctx.beginPath()
      ctx.moveTo(0, chart.py(pts[0][1]))
      for (const p of pts) ctx.lineTo(chart.px(p[0]), chart.py(p[1]))
      ctx.lineTo(chart.width, chart.py(pts[pts.length - 1][1]))
      ctx.stroke()
      if (chart.editable) {
        for (let pi = 0; pi < pts.length; pi++) {
          const hot = gi === chart.tipGraph && pi === chart.tipPoint
          ctx.beginPath()
          ctx.arc(chart.px(pts[pi][0]), chart.py(pts[pi][1]), Style.space(hot ? 5 : 3), 0, Math.PI * 2)
          ctx.fillStyle = hot ? Commons.Color.accent : Commons.Color.popups.background
          ctx.fill()
          ctx.lineWidth = 1.4
          ctx.strokeStyle = hot ? Commons.Color.accent : col
          ctx.stroke()
        }
      }
      const t = chart.temp(g.source)
      if (t === null || t === undefined) continue
      const x = Math.round(chart.px(t)) + 0.5
      ctx.strokeStyle = Qt.rgba(col.r, col.g, col.b, 0.45)
      ctx.lineWidth = 1
      ctx.setLineDash([3, 3])
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, chart.height); ctx.stroke()
      ctx.setLineDash([])
      ctx.fillStyle = col
      ctx.beginPath()
      ctx.arc(x, chart.py(chart.interp(pts, t) * chart.grow), Style.space(3), 0, Math.PI * 2)
      ctx.fill()
    }
  }
  MouseArea {
    anchors.fill: parent
    enabled: chart.editable
    hoverEnabled: true
    preventStealing: true   // a drag is the chart's from the first pixel, inside the scrolling wide view
    cursorShape: containsMouse && chart.pointAt(mouseX, mouseY) !== null ? Qt.SizeAllCursor : Qt.ArrowCursor
    onPressed: function(mouse) {
      const hit = chart.pointAt(mouse.x, mouse.y)
      if (!hit) { mouse.accepted = false; return }
      chart.dragGraph = hit[0]
      chart.dragPoint = hit[1]
      chart.pointPicked(hit[0], hit[1])
    }
    onPositionChanged: function(mouse) {
      if (chart.dragGraph < 0) return
      chart.pointMoved(chart.dragGraph, chart.dragPoint, chart.lo + mouse.x / chart.width * (chart.hi - chart.lo),
                       (chart.height - 2 - mouse.y) / (chart.height - 4) * 100)
    }
    onReleased: { chart.dragGraph = -1; chart.dragPoint = -1 }
    onCanceled: { chart.dragGraph = -1; chart.dragPoint = -1 }
  }
  PlainText {
    anchors.left: parent.left
    anchors.top: parent.top
    anchors.margins: Style.space(3)
    color: Qt.darker(chart.widget.popupText, 1.6)
    text: chart.strings.t("cards.axis")
  }
  PlainText {   // an overlay's offset, which the drawn curves don't include
    visible: chart.offset !== null && chart.offset !== undefined
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.margins: Style.space(3)
    font.bold: true
    text: !visible ? "" : chart.offset.length === 1
      ? chart.strings.t("cards.offset").arg(Commons.I18n.formatNumber(chart.offset[0][1]))
      : chart.strings.t("cards.offset_curve")
  }
  Rectangle {   // the point being dragged or under the keyboard cursor, in numbers
    readonly property var pt: chart.tipGraph >= 0 && chart.tipGraph < chart.graphs.length
      && chart.tipPoint < chart.graphs[chart.tipGraph].points.length ? chart.graphs[chart.tipGraph].points[chart.tipPoint] : null
    visible: pt !== null && chart.editable
    x: pt ? Math.max(0, Math.min(chart.width - width, chart.px(pt[0]) - width / 2)) : 0
    y: pt ? (chart.py(pt[1]) - height - Style.space(8) < 0 ? chart.py(pt[1]) + Style.space(8) : chart.py(pt[1]) - height - Style.space(8)) : 0
    width: tipText.implicitWidth + Style.space(8)
    height: tipText.implicitHeight + Style.space(4)
    radius: Style.space(3)
    color: Commons.Color.popups.background
    border.width: 1
    border.color: Commons.Color.accent
    PlainText {
      id: tipText
      anchors.centerIn: parent
      font.bold: true
      text: parent.pt ? chart.strings.t("cards.point").arg(Commons.I18n.formatNumber(parent.pt[0]))
        .arg(Commons.I18n.formatNumber(parent.pt[1])) : ""
    }
  }
}
