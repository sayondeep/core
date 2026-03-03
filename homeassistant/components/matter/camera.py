"""Matter camera."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from matter.clusters import Objects as clusters
from matter.clusters.Types import NullValue
from matter.ChipDeviceCtrl import TransportPayloadCapability
from webrtc_models import RTCIceCandidateInit

from homeassistant.components.camera import (
    Camera,
    CameraEntityDescription,
    CameraEntityFeature,
)
from homeassistant.components.camera.webrtc import (
    WebRTCAnswer,
    WebRTCCandidate,
    WebRTCError,
    WebRTCSendMessage,
    WebRTCSession,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import LOGGER
from .entity import MatterEntity, MatterEntityDescription
from .helpers import get_matter
from .models import MatterDiscoverySchema
from matter_server.common.models import EventType, WebRTCCallbackData

# The WebRTC Transport Requestor server is registered on this dynamic endpoint
# on the controller (python-matter-server) side. This matches
# kWebRTCRequesterDynamicEndpointId in the Matter SDK.
# The camera uses this endpoint ID to send Answer/ICE callbacks back to us.
WEBRTC_REQUESTOR_ENDPOINT_ID = 1

# Default stream parameters matching the camera-controller example
DEFAULT_MIN_FRAME_RATE = 30
DEFAULT_MAX_FRAME_RATE = 120
DEFAULT_MIN_WIDTH = 640
DEFAULT_MIN_HEIGHT = 480
DEFAULT_MAX_WIDTH = 1920
DEFAULT_MAX_HEIGHT = 1080
DEFAULT_MIN_BIT_RATE = 10000
DEFAULT_MAX_BIT_RATE = 10000
DEFAULT_KEY_FRAME_INTERVAL = 4000
DEFAULT_AUDIO_CHANNEL_COUNT = 1
DEFAULT_AUDIO_SAMPLE_RATE = 48000
DEFAULT_AUDIO_BIT_RATE = 20000
DEFAULT_AUDIO_BIT_DEPTH = 24


def _get_field(response: Any, field_name: str) -> Any:
    """Get a field from a command response that may be a dict or dataclass.

    Command responses arrive as dicts when deserialized from the WebSocket JSON
    protocol, but may also be dataclass instances if returned directly.
    """
    if isinstance(response, dict):
        return response.get(field_name)
    return getattr(response, field_name, None)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Matter Camera from Config Entry."""
    matter = get_matter(hass)
    matter.register_platform_handler(Platform.CAMERA, async_add_entities)


@dataclass(frozen=True, kw_only=True)
class MatterCameraEntityDescription(CameraEntityDescription, MatterEntityDescription):
    """Describe Matter Camera entities."""


class MatterCamera(MatterEntity, Camera):
    """Representation of a Matter camera.

    Architecture (from the camera-controller example):
    - The camera device has WebRTCTransportProvider (0x0553) as a SERVER cluster.
      We send commands TO this cluster on the camera.
    - The camera device has CameraAvStreamManagement (0x0551) as a SERVER cluster.
      We use this for video/audio stream allocation.
    - The controller (python-matter-server) has WebRTCTransportRequestor (0x0554) as a
      SERVER cluster. The camera sends Answer/ICECandidates/End callbacks TO this cluster.

    WebRTC Flow (ProvideOffer) - matching camera-controller liveview:
    1. Controller → Camera: VideoStreamAllocate on CameraAvStreamManagement
    2. Camera → Controller: VideoStreamAllocateResponse(videoStreamID)
    3. Controller → Camera: AudioStreamAllocate on CameraAvStreamManagement (optional)
    4. Camera → Controller: AudioStreamAllocateResponse(audioStreamID)
    5. Controller → Camera: ProvideOffer(SDP offer, videoStreamID) on WebRTCTransportProvider
    6. Camera → Controller: ProvideOfferResponse(webRTCSessionID)
    7. Camera → Controller: Answer(SDP answer) on WebRTCTransportRequestor (callback)
    8. Controller → Camera: ProvideICECandidates on WebRTCTransportProvider
    9. Camera → Controller: ICECandidates on WebRTCTransportRequestor (callback)
    """

    entity_description: MatterCameraEntityDescription

    def __init__(
        self,
        matter_client: Any,
        endpoint: Any,
        entity_info: Any,
    ) -> None:
        """Initialize Matter camera."""
        MatterEntity.__init__(self, matter_client, endpoint, entity_info)
        Camera.__init__(self)
        # Set supported features as instance attribute
        # This ensures the Camera base class correctly reports WebRTC capability
        self._attr_supported_features = CameraEntityFeature.STREAM
        self._webrtc_sessions: dict[str, dict[str, Any]] = {}
        self._video_streams: dict[str, int] = {}  # ha_session_id -> videoStreamID
        self._audio_streams: dict[str, int] = {}  # ha_session_id -> audioStreamID
        self._attr_is_on = True
        # Map of webRTCSessionID (Matter uint16) -> session_id (HA string)
        self._session_id_map: dict[int, str] = {}
        # Queue ICE candidates that arrive before the session is established
        self._pending_ice_candidates: dict[str, list[RTCIceCandidateInit]] = {}
        # Track whether ProvideOffer has been sent for a session
        self._offer_sent: set[str] = set()
        # Track whether the Answer has been received from the camera.
        # ICE candidates must NOT be sent until after the Answer arrives,
        # because ProvideICECandidates changes the camera's state machine
        # from SendingAnswer to SendingICECandidates, which prevents the
        # camera from ever sending the Answer command back to us.
        self._answer_received: set[str] = set()

    @property
    def available(self) -> bool:
        """Return True if entity is available."""
        return self._endpoint.node.available and super().available

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return bytes of camera image."""
        # Snapshots could be implemented via CameraAvStreamManagement.Commands.SnapshotStreamAllocate
        return None

    async def stream_source(self) -> str | None:
        """Return the source of the stream."""
        # Matter cameras use WebRTC, not a direct stream source
        return None

    async def async_handle_async_webrtc_offer(
        self, offer_sdp: str, session_id: str, send_message: WebRTCSendMessage
    ) -> None:
        """Handle the WebRTC offer from the Home Assistant frontend.

        This follows the camera-controller liveview flow:
        1. Allocate video stream (VideoStreamAllocate)
        2. Allocate audio stream (AudioStreamAllocate)
        3. Send ProvideOffer with SDP offer and stream IDs
        4. Wait for Answer callback from camera
        """
        LOGGER.debug(
            "Handling WebRTC offer for camera %s, session %s",
            self.entity_id,
            session_id,
        )

        # Store session info for handling callbacks
        self._webrtc_sessions[session_id] = {
            "send_message": send_message,
            "offer_sdp": offer_sdp,
        }
        self._pending_ice_candidates[session_id] = []

        try:
            # Step 1: Allocate a video stream on the camera
            LOGGER.debug("Allocating video stream for session %s", session_id)
            video_stream_response = await self.send_device_command(
                command=clusters.CameraAvStreamManagement.Commands.VideoStreamAllocate(
                    streamUsage=clusters.Globals.Enums.StreamUsageEnum.kLiveView,
                    videoCodec=clusters.CameraAvStreamManagement.Enums.VideoCodecEnum.kH264,
                    minFrameRate=DEFAULT_MIN_FRAME_RATE,
                    maxFrameRate=DEFAULT_MAX_FRAME_RATE,
                    minResolution=clusters.CameraAvStreamManagement.Structs.VideoResolutionStruct(
                        width=DEFAULT_MIN_WIDTH,
                        height=DEFAULT_MIN_HEIGHT,
                    ),
                    maxResolution=clusters.CameraAvStreamManagement.Structs.VideoResolutionStruct(
                        width=DEFAULT_MAX_WIDTH,
                        height=DEFAULT_MAX_HEIGHT,
                    ),
                    minBitRate=DEFAULT_MIN_BIT_RATE,
                    maxBitRate=DEFAULT_MAX_BIT_RATE,
                    keyFrameInterval=DEFAULT_KEY_FRAME_INTERVAL,
                ),
            )

            video_stream_id = None
            if video_stream_response is not None:
                video_stream_id = _get_field(video_stream_response, "videoStreamID")
                if video_stream_id is not None:
                    self._video_streams[session_id] = video_stream_id
                    LOGGER.debug(
                        "Video stream allocated: videoStreamID=%d",
                        video_stream_id,
                    )

            # Step 2: Allocate an audio stream on the camera
            LOGGER.debug("Allocating audio stream for session %s", session_id)
            audio_stream_id = None
            try:
                audio_stream_response = await self.send_device_command(
                    command=clusters.CameraAvStreamManagement.Commands.AudioStreamAllocate(
                        streamUsage=clusters.Globals.Enums.StreamUsageEnum.kLiveView,
                        audioCodec=clusters.CameraAvStreamManagement.Enums.AudioCodecEnum.kOpus,
                        channelCount=DEFAULT_AUDIO_CHANNEL_COUNT,
                        sampleRate=DEFAULT_AUDIO_SAMPLE_RATE,
                        bitRate=DEFAULT_AUDIO_BIT_RATE,
                        bitDepth=DEFAULT_AUDIO_BIT_DEPTH,
                    ),
                )

                if audio_stream_response is not None:
                    audio_stream_id = _get_field(audio_stream_response, "audioStreamID")
                    if audio_stream_id is not None:
                        self._audio_streams[session_id] = audio_stream_id
                        LOGGER.debug(
                            "Audio stream allocated: audioStreamID=%d",
                            audio_stream_id,
                        )
            except Exception as err:
                # Audio allocation is optional - continue without it
                LOGGER.debug("Audio stream allocation failed (non-fatal): %s", err)

            # Step 3: Send ProvideOffer to the camera's WebRTCTransportProvider
            LOGGER.debug(
                "Sending ProvideOffer to camera for session %s "
                "(videoStreamID=%s, audioStreamID=%s)",
                session_id,
                video_stream_id,
                audio_stream_id,
            )

            # Use the dedicated WebRTC Provider command path which handles
            # the response in C++ to call UpsertSession() on the WebRTC
            # Transport Requestor server before the camera sends callbacks.
            # This prevents NOT_FOUND errors on Answer/ICECandidates.
            provide_offer_response = (
                await self.matter_client.send_webrtc_provider_command(
                    node_id=self._endpoint.node.node_id,
                    endpoint_id=self._endpoint.endpoint_id,
                    command=clusters.WebRTCTransportProvider.Commands.ProvideOffer(
                        webRTCSessionID=NullValue,
                        sdp=offer_sdp,
                        streamUsage=clusters.Globals.Enums.StreamUsageEnum.kLiveView,
                        originatingEndpointID=WEBRTC_REQUESTOR_ENDPOINT_ID,
                        videoStreamID=video_stream_id,
                        audioStreamID=audio_stream_id,
                        ICEServers=None,
                        ICETransportPolicy=None,
                    ),
                )
            )

            if provide_offer_response is not None:
                actual_session_id = _get_field(
                    provide_offer_response, "webRTCSessionID"
                )
                resp_video_id = _get_field(
                    provide_offer_response, "videoStreamID"
                )
                resp_audio_id = _get_field(
                    provide_offer_response, "audioStreamID"
                )
                LOGGER.debug(
                    "ProvideOfferResponse received: webRTCSessionID=%s, "
                    "videoStreamID=%s, audioStreamID=%s",
                    actual_session_id,
                    resp_video_id,
                    resp_audio_id,
                )

                if actual_session_id is not None:
                    # Map the Matter session ID to our HA session ID
                    self._session_id_map[actual_session_id] = session_id

                # Update stream IDs if camera returned different ones
                if (
                    resp_video_id not in (None, NullValue)
                    and session_id not in self._video_streams
                ):
                    self._video_streams[session_id] = resp_video_id
                if (
                    resp_audio_id not in (None, NullValue)
                    and session_id not in self._audio_streams
                ):
                    self._audio_streams[session_id] = resp_audio_id

            # Mark that the offer has been sent
            self._offer_sent.add(session_id)

            # Notify frontend that WebRTC session setup has started
            send_message(WebRTCSession(session_id))

            # NOTE: ICE candidates are NOT flushed here. They are held until
            # the Answer callback arrives from the camera. Sending
            # ProvideICECandidates before the camera generates its SDP answer
            # overwrites the camera's state machine from SendingAnswer to
            # SendingICECandidates, which prevents the camera from sending
            # its Answer command back to us.

            LOGGER.debug(
                "ProvideOffer sent, waiting for Answer callback from camera "
                "for session %s",
                session_id,
            )

        except Exception as err:
            LOGGER.error("Error setting up WebRTC stream: %s", err)
            # Clean up on error
            await self._cleanup_session(session_id)
            send_message(
                WebRTCError(
                    code="webrtc_offer_failed",
                    message=f"Failed to set up stream: {err}",
                )
            )

    async def async_on_webrtc_candidate(
        self, session_id: str, candidate: RTCIceCandidateInit
    ) -> None:
        """Handle a WebRTC ICE candidate from the frontend.

        If the ProvideOffer hasn't been sent yet, queue the candidate.
        Otherwise, send it to the camera via ProvideICECandidates.
        """
        if session_id not in self._webrtc_sessions:
            LOGGER.warning("Received ICE candidate for unknown session: %s", session_id)
            return

        # Queue candidates until ProvideOffer has been sent AND the Answer
        # has been received from the camera. Sending ProvideICECandidates
        # before the Answer overwrites the camera's state machine and
        # prevents it from sending the Answer.
        if session_id not in self._answer_received:
            reason = (
                "offer not yet sent"
                if session_id not in self._offer_sent
                else "answer not yet received"
            )
            LOGGER.debug(
                "Queuing ICE candidate for session %s (%s)",
                session_id,
                reason,
            )
            if session_id in self._pending_ice_candidates:
                self._pending_ice_candidates[session_id].append(candidate)
            return

        await self._send_ice_candidate(session_id, candidate)

    async def _send_ice_candidate(
        self, session_id: str, candidate: RTCIceCandidateInit
    ) -> None:
        """Send a single ICE candidate to the camera."""
        webrtc_session_id = self._find_webrtc_session_id(session_id)
        if webrtc_session_id is None:
            LOGGER.warning("No webRTCSessionID found for session: %s", session_id)
            return

        try:
            ice_candidate_dict = candidate.to_dict()

            ice_candidate_struct = clusters.Globals.Structs.ICECandidateStruct(
                candidate=ice_candidate_dict.get("candidate", ""),
                SDPMid=ice_candidate_dict.get("sdpMid", NullValue),
                SDPMLineIndex=ice_candidate_dict.get("sdpMLineIndex", NullValue),
            )

            await self.send_device_command(
                command=clusters.WebRTCTransportProvider.Commands.ProvideICECandidates(
                    webRTCSessionID=webrtc_session_id,
                    ICECandidates=[ice_candidate_struct],
                ),
                payload_capability=TransportPayloadCapability.LARGE_PAYLOAD,
            )
        except Exception as err:
            LOGGER.error("Error sending ICE candidate to camera: %s", err)

    async def _flush_pending_ice_candidates(self, session_id: str) -> None:
        """Send any queued ICE candidates for a session."""
        candidates = self._pending_ice_candidates.pop(session_id, [])
        if candidates:
            LOGGER.debug(
                "Flushing %d queued ICE candidates for session %s",
                len(candidates),
                session_id,
            )
            for candidate in candidates:
                await self._send_ice_candidate(session_id, candidate)

    def _find_webrtc_session_id(self, session_id: str) -> int | None:
        """Find the Matter webRTCSessionID for a given HA session_id."""
        for webrtc_id, ha_session_id in self._session_id_map.items():
            if ha_session_id == session_id:
                return webrtc_id
        return None

    @callback
    def close_webrtc_session(self, session_id: str) -> None:
        """Close a WebRTC session."""
        if session_id not in self._webrtc_sessions:
            return

        webrtc_session_id = self._find_webrtc_session_id(session_id)

        # Schedule cleanup as a background task
        asyncio.create_task(
            self._close_webrtc_session_async(session_id, webrtc_session_id)
        )

    async def _close_webrtc_session_async(
        self, session_id: str, webrtc_session_id: int | None
    ) -> None:
        """Asynchronously close a WebRTC session."""
        try:
            if webrtc_session_id is not None:
                # Send EndSession to camera's WebRTCTransportProvider
                await self.send_device_command(
                    command=clusters.WebRTCTransportProvider.Commands.EndSession(
                        webRTCSessionID=webrtc_session_id,
                        reason=clusters.Globals.Enums.WebRTCEndReasonEnum.kUserHangup,
                    ),
                    payload_capability=TransportPayloadCapability.LARGE_PAYLOAD,
                )

            # Deallocate video stream
            video_stream_id = self._video_streams.get(session_id)
            if video_stream_id is not None:
                try:
                    await self.send_device_command(
                        command=clusters.CameraAvStreamManagement.Commands.VideoStreamDeallocate(
                            videoStreamID=video_stream_id,
                        ),
                    )
                except Exception as err:
                    LOGGER.debug("Error deallocating video stream: %s", err)

            # Deallocate audio stream
            audio_stream_id = self._audio_streams.get(session_id)
            if audio_stream_id is not None:
                try:
                    await self.send_device_command(
                        command=clusters.CameraAvStreamManagement.Commands.AudioStreamDeallocate(
                            audioStreamID=audio_stream_id,
                        ),
                    )
                except Exception as err:
                    LOGGER.debug("Error deallocating audio stream: %s", err)

        except Exception as err:
            LOGGER.error("Error closing WebRTC session: %s", err)
        finally:
            await self._cleanup_session(session_id, webrtc_session_id)

    async def _cleanup_session(
        self,
        session_id: str,
        webrtc_session_id: int | None = None,
    ) -> None:
        """Clean up all state for a session."""
        self._webrtc_sessions.pop(session_id, None)
        self._video_streams.pop(session_id, None)
        self._audio_streams.pop(session_id, None)
        self._pending_ice_candidates.pop(session_id, None)
        self._offer_sent.discard(session_id)
        self._answer_received.discard(session_id)
        if webrtc_session_id is not None:
            self._session_id_map.pop(webrtc_session_id, None)
        else:
            # Remove any mapping for this session_id
            to_remove = [
                k for k, v in self._session_id_map.items() if v == session_id
            ]
            for k in to_remove:
                self._session_id_map.pop(k, None)

    async def async_added_to_hass(self) -> None:
        """Handle being added to Home Assistant."""
        await super().async_added_to_hass()

        # Subscribe to WEBRTC_CALLBACK events to receive WebRTC Answer and ICE candidates
        # from the WebRTCTransportRequestor server on the controller side.
        self._unsubscribes.append(
            self.matter_client.subscribe_events(
                callback=self._on_webrtc_callback,
                event_filter=EventType.WEBRTC_CALLBACK,
            )
        )

    @callback
    def _on_webrtc_callback(
        self,
        event: EventType,
        data: WebRTCCallbackData | dict,
    ) -> None:
        """Handle WebRTC callback events from python-matter-server.

        The camera sends Answer/ICECandidates/End commands to the controller's
        WebRTCTransportRequestor server. python-matter-server forwards these as
        WEBRTC_CALLBACK events.
        """
        # data may arrive as a dict (from JSON deserialization) or dataclass
        if isinstance(data, dict):
            webrtc_session_id = data.get("webrtc_session_id")
            event_type = data.get("event_type")
            event_data = data.get("data") or {}
        else:
            webrtc_session_id = data.webrtc_session_id
            event_type = data.event_type
            event_data = data.data or {}

        if webrtc_session_id is None:
            return

        # Find the corresponding HA session_id
        session_id = self._session_id_map.get(webrtc_session_id)
        if session_id is None or session_id not in self._webrtc_sessions:
            return

        send_message = self._webrtc_sessions[session_id].get("send_message")
        if not send_message:
            return

        # Handle WebRTC Answer from camera
        if event_type == "answer":
            answer_sdp = event_data.get("sdp")
            if answer_sdp:
                LOGGER.debug(
                    "Received WebRTC Answer for session %s (webrtc_session_id: %d)",
                    session_id,
                    webrtc_session_id,
                )
                send_message(WebRTCAnswer(answer=answer_sdp))

                # Now that the camera has sent its Answer, it's safe to send
                # ICE candidates. Mark answer as received and flush any queued.
                self._answer_received.add(session_id)
                asyncio.create_task(
                    self._flush_pending_ice_candidates(session_id)
                )

        # Handle ICE Candidates from camera
        elif event_type == "ice_candidates":
            ice_candidates = event_data.get("ICECandidates", [])
            if ice_candidates:
                LOGGER.debug(
                    "Received %d ICE candidates for session %s",
                    len(ice_candidates),
                    session_id,
                )
                for candidate_data in ice_candidates:
                    candidate = RTCIceCandidateInit(
                        candidate=candidate_data.get("candidate", ""),
                        sdp_m_line_index=candidate_data.get("sdpMLineIndex"),
                        sdp_mid=candidate_data.get("sdpMid"),
                    )
                    send_message(WebRTCCandidate(candidate=candidate))

        # Handle End from camera
        elif event_type == "end":
            LOGGER.debug(
                "Camera ended WebRTC session %s (reason: %s)",
                session_id,
                event_data.get("reason"),
            )
            asyncio.create_task(
                self._cleanup_session(session_id, webrtc_session_id)
            )

    async def async_turn_on(self) -> None:
        """Turn on camera.

        For Matter cameras, this ensures the camera is ready for streaming.
        The actual stream will start when the frontend requests it via WebRTC.

        To automatically show the camera stream when doorbell is pressed, create
        an automation with:
        - Trigger: Event entity (event.doorbell_entity_id) with event_type "initial_press"
        - Action: Use browser_mod.popup service to open camera view, or navigate to camera page
        """
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self) -> None:
        """Turn off camera.

        For Matter cameras, this stops any active streams and marks the camera as off.
        """
        # Clean up any active WebRTC sessions
        for session_id in list(self._webrtc_sessions.keys()):
            await self._cleanup_session(session_id, None)
        self._attr_is_on = False
        self.async_write_ha_state()

    @callback
    def _update_from_device(self) -> None:
        """Update data from Matter device."""
        # Camera entity state is managed via WebRTC session commands/events
        pass


# Discovery schema for Matter Camera device type
#
# Camera devices are identified by the presence of the WebRTCTransportProvider
# cluster (0x0553) which is a MANDATORY SERVER cluster on camera devices.
# This cluster handles WebRTC session signaling (ProvideOffer, ProvideAnswer, etc.)
DISCOVERY_SCHEMAS = [
    MatterDiscoverySchema(
        platform=Platform.CAMERA,
        entity_description=MatterCameraEntityDescription(
            key="MatterCamera",
            name=None,
        ),
        entity_class=MatterCamera,
        required_attributes=(
            # WebRTCTransportProvider.CurrentSessions is a server attribute on the camera
            # It will be read during the device interview (wildcard read)
            clusters.WebRTCTransportProvider.Attributes.CurrentSessions,
        ),
        # Allow None/empty values since CurrentSessions is empty when no sessions active
        allow_none_value=True,
    ),
]
