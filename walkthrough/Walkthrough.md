# Driver Monitor | Narrated walkthrough

Dashboard captures use anonymized data. The live panel is reconstructed from S01 event 2. The R charts use a separate copy with derived fields restored.

## 00:00  Driver Monitor

How does a phone in view become an alert, an event, and finally a bar on a chart?

We'll follow one example through Driver Monitor, using five saved sessions with the driver's name replaced.

This is an educational prototype. Use a stationary setup or recorded footage for demonstrations.

## 00:20  Launch the dashboard

On Windows, install Python 3.11 and run the setup batch file once to prepare the environment.

Open the run batch file. The dashboard runs locally on port eighty seven sixty five.

Install R separately to run the statistical analysis. The camera models are already in the models folder.

## 00:43  Identify the driver

Start with a driver ID and record whether the person wears glasses.

With permission, enable face saving once. Recognition compares the face with local profiles during calibration.

An unknown face falls back to the typed ID. Removing a profile keeps the driver's sessions.

## 01:03  Choose a source

Camera zero is the usual starting point. Try another number for a USB camera.

Record the camera angle and lighting so you can compare conditions later.

Choose a recorded video to replace the webcam. The dashboard accepts the four formats shown here.

## 01:22  Choose the alerts

Keep object detection on for phone, food, and drink checks. Switch it off for faster face tracking.

Sound alerts can beep or speak a warning in the browser. You can also run silently.

Leave test mode off for an ordinary session. Click Start monitoring when the camera is ready.

## 01:43  Calibrate for five seconds

Look straight ahead with your eyes open. MediaPipe tracks facial landmarks during calibration.

Eye aspect ratio measures eyelid opening relative to eye width. Here we use the first session's baseline.

The app also records your neutral head angles. Press C to recalibrate if the camera moves.

## 02:05  When do eyes trigger an alert?

Below three quarters of the baseline, the eyes count as closed. A continuous second and a half triggers Drowsy.

The app also checks how often the eyes are closed. Thirty percent or more can trigger the same warning.

More than twenty five blinks per minute is a third trigger. Both rolling checks need thirty seconds of data.

## 02:29  When does a glance count?

Head direction is measured relative to calibration. Turning beyond twenty degrees sideways crosses the yaw threshold.

Looking up or down has a separate limit of eighteen degrees. Roll is recorded as well.

The direction must stay away for two seconds. Losing the face for two seconds also triggers Distracted.

## 02:51  What does the camera see?

The object model checks alternate frames. A visible phone can count anywhere in the image.

Food and drinks need to be near the face. A nearby hand can support a weaker drink detection.

The detector smooths its results. In a full window of fifteen checks, nine positive detections meet the threshold.

## 03:14  What if the object is hidden?

A second detector follows hands. A gripping hand at the ear for three seconds suggests a call.

For drinking, it looks for a grip at the mouth and a backward head tilt lasting six tenths of a second.

A brief gripping motion at the mouth followed by chewing within ten seconds suggests eating. These clues can be wrong.

## 03:36  One state at a time

If several detectors fire, drowsiness takes priority over phone use, which takes priority over distraction.

Drinking and eating come next. The state returns to Normal when no warning remains.

A short hold reduces flicker. The default gap between alert beeps is four seconds.

## 03:57  Read a phone alert

Here's a reconstruction of the second event in session one. The phone alert appears even with the head facing forward.

Eighty percent is the detector's average confidence for this event. It doesn't tell us how often the app is right.

Below the warning, check eye openness, blink rate, eye closure over the last minute, and head direction.

## 04:21  Record the actual behavior

For a labeled trial, turn on test mode before starting. Have an observer mark what really happens.

For example, press three when phone use begins and zero when the person returns to normal.

The app saves these labels separately from predictions. R reserves test sessions for accuracy analysis.

## 04:43  Stop and save

Press M to toggle sound. The visual warning remains available.

If the driver changes position, use Recalibrate to establish a new baseline.

Click Stop session, or press Q or Escape. The logger closes the last event and writes the session summary.

## 05:03  Three files share a session ID

The sessions file holds the driver, conditions, calibration values, duration, and event totals.

Each continuous stretch in one state becomes an event, including Normal. The row records timing and the trigger.

About once a second, the app saves a snapshot with measurements and predictions. This is how we estimate time shares.

## 05:27  Find a saved drive

Open Sessions. Search the current page by driver or session, then choose View to inspect a drive.

Refresh reloads the list. Use the arrows to move between pages as the collection grows.

Deletion removes selected sessions and their linked events and samples. The dashboard blocks deletion during monitoring.

## 05:50  Trace the two alerts

Session one begins with almost twenty nine seconds of normal activity.

Two phone events follow, separated by a short return to normal. Both point to the cell phone detector.

That adds up to seven point eight seven seconds of phone alerts. Choose See statistics for a trip summary.

## 06:10  Read the trip report

Choose one session to see its report and filter the charts that support that selection.

The orange segments show when phone use was flagged. The longest warning lasted about four point six seconds.

Print report opens the browser's print dialog. Show all sessions returns to the wider comparison.

## 06:32  From logs to charts

Run analysis calls the R scripts. In this checkout the time pattern step stops because the minute field is missing.

For these charts, a separate copy derives minutes from elapsed seconds, marks risky events, and sets behavior categories.

The scripts write result tables here. Check that the session IDs match your logs before using saved results.

## 06:58  Counts and time tell different stories

Across five sessions, the app flagged phone use twenty four times. That's almost a quarter of all events.

By sampled time, phone use accounts for only thirteen point three percent. The two percentages answer different questions.

Normal accounts for seventy one point seven percent of samples. No sample was classified as drinking.

## 07:23  Compare time and frequency

Compare time shares within each session, then examine how long individual drowsy and distracted events lasted.

The time analysis groups samples by minute and by half. Here the two halves have similar shares of flagged activity.

Compare confidence by behavior. To compare drives of different lengths, use risky events per minute.

## 07:46  How the risk score works

Normal gets zero points. Eating and drinking get one, distraction gets two, and phone use and drowsiness get three.

R divides total points by the maximum possible and scales to a hundred. Session one has too few samples to qualify.

Session three scores highest here. The same formula also summarizes eligible samples by driver.

## 08:12  Check the evidence

A confusion matrix compares true labels with predictions. These five sessions have no test labels, so accuracy is unknown.

The chi square test asks whether the mix of flagged behaviors differs across drivers, or across sessions for one driver.

The second test compares event durations across behaviors. Five sessions from one driver limit what we can conclude.

## 08:38  Other ways to run the project

The desktop option opens the alternative dashboard. The browser version also supports a custom port.

For a recorded clip without a dashboard, use headless mode. Add a driver ID or disable audio as needed.

Adjust thresholds in the configuration file. The test suite checks the implementation separately from detection accuracy.

## 09:03  Review before drawing conclusions

Low light, sunglasses, and hidden objects can all affect what the camera detects.

We traced two phone alerts from a single drive to the event log, then compared them with the full set of sessions.

To find out how reliable those alerts are, collect labeled trials across more people and conditions in a stationary setup.
