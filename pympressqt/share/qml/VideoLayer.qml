import QtQuick
import QtMultimedia

VideoOutput {
    endOfStreamPolicy: VideoOutput.KeepLastFrame
    fillMode: VideoOutput.PreserveAspectFit
}
