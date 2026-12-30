package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Test

/** на время разговора чужая музыка — на паузу, после — снова играет. */
class FocusHoldTest {
    private var requests = 0
    private var abandons = 0
    private fun hold(granted: Boolean = true) = FocusHold({ requests++; granted }, { abandons++ })

    @Test fun holdTwiceRequestsOnce() {
        val h = hold()
        h.hold(); h.hold()
        assertEquals(1, requests)
    }

    @Test fun releaseWithoutHoldDoesNothing() {
        hold().release()
        assertEquals(0, abandons)
    }

    @Test fun releaseAfterHoldAbandonsOnce() {
        val h = hold()
        h.hold(); h.release(); h.release()
        assertEquals(1, abandons)
    }

    @Test fun deniedFocusRetriedOnNextHold() {
        val h = hold(granted = false)
        h.hold(); h.hold(); h.release()
        assertEquals(2, requests)
        assertEquals(0, abandons)
    }

    @Test fun holdAgainAfterRelease() {
        val h = hold()
        h.hold(); h.release(); h.hold()
        assertEquals(2, requests)
    }
}
