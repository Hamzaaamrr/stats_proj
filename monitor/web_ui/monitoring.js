(() => {
  const labels = {
    checking: "Checking…", enrolled: "Face enrolled", verified: "Verified",
    mismatch: "Face mismatch", no_face: "Inconclusive", unavailable: "Unavailable"
  };
  window.verificationLabel = status => labels[status] || "Not checked";

  const SPOKEN = {
    Drowsy: "You look tired. Stay alert.",
    Distracted: "Eyes on the road.",
    "Using Phone": "Put the phone down.",
    Eating: "Please focus on driving.",
    Drinking: "Please focus on driving.",
  };
  const REPEAT_MS = 8000; // say it again every 8 seconds while it continues
  let spokenBehavior = "";
  let spokenAt = 0;

  const synth = window.speechSynthesis;
  let current = null;
  function stop() {
    if (current) {
      current.onerror = null;
      current = null;
      synth.cancel();
    }
    spokenBehavior = "";
  }
  window.addEventListener("pagehide", stop);
  window.driveSpeech = {
    supported: Boolean(synth && window.SpeechSynthesisUtterance),
    stop,
    warn(behavior, metrics, fallback) {
      if (!SPOKEN[behavior] || !metrics.voice_alerts || metrics.audio_enabled === false) {
        stop();
        return;
      }
      const now = Date.now();
      if (behavior === spokenBehavior && now - spokenAt < REPEAT_MS) return;
      stop();
      spokenBehavior = behavior;
      spokenAt = now;
      if (!this.supported) return fallback?.();
      try {
        const line = new SpeechSynthesisUtterance(SPOKEN[behavior]);
        current = line;
        line.lang = "en-US";
        line.rate = 1.05;
        line.onend = () => { if (current === line) current = null; };
        line.onerror = () => {
          if (current !== line) return;
          current = null;
          fallback?.();
        };
        synth.speak(line);
      } catch {
        current = null;
        fallback?.();
      }
    }
  };
})();
