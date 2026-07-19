package com.basit.truerandom

data class PlaybackInfo(
    val trackUri: String,
    val trackName: String,
    val artistNames: String,
    val progressMs: Int,
    val durationMs: Int,
    val isPlaying: Boolean,
    val deviceId: String? = null,
    val deviceName: String? = null,
)

data class Device(
    val id: String,
    val name: String,
    val type: String,
    val isActive: Boolean,
)
