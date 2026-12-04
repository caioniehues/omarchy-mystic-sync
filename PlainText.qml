import QtQuick
import qs.Commons
import qs.Commons as Commons

// The plugin's text: plain, so markup in a name or an error never renders, in the shell's font, the popup colour
// and caption size unless a use sets its own.
Text {
  textFormat: Text.PlainText
  color: Commons.Color.popups.text
  font.family: Style.font.family
  font.pixelSize: Style.font.caption
}
