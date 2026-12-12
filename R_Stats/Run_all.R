#RUN EVERYTHING
#set working directory to this folder first: Session > Set Working Directory > To Source File Location
#the app's "Run analysis" button also runs this file

if (!interactive()) pdf(NULL) #when the app runs it, don't draw the R charts

unlink("output/*.csv") #remove old results so nothing out of date is shown
source("Load_data.R")

if (nrow(samples) == 0) {
  cat("No real drives saved yet. Record a session first.\n")
} else {
  source("Stat1_frequency.R")
  source("Stat2_time_per_session.R")
  source("Stat3_durations.R")
  source("Stat4_time_patterns.R")
  source("Stat5_confidence.R")
  source("Stat6_session_comparison.R")
  source("Stat8_risk_score.R")
  source("Stat9_tests.R")
}
source("Stat7_accuracy.R") #uses only test-mode drives
