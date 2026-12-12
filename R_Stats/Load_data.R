#Loading data from the 3 CSV files.
#set working directory to this folder first: Session > Set Working Directory > To Source File Location


sessions <- read.csv("../data/sessions.csv")
events <- read.csv("../data/events.csv")
samples <- read.csv("../data/samples.csv")
driver <- Sys.getenv("STATS_DRIVER")
if (nzchar(driver)) {  
  sessions <- sessions[sessions$Driver_ID %in% driver, ]
  events <- events[events$Session_ID %in% sessions$Session_ID, ]
  samples <- samples[samples$Session_ID %in% sessions$Session_ID, ]
}
dir.create("output", showWarnings = FALSE) #all result tables go in R_Stats/output
behaviors = c("Normal", "Drowsy", "Using Phone", "Distracted", "Drinking", "Eating")
events$Behavior = factor(events$Behavior, levels = behaviors)
samples$Behavior = factor(samples$Behavior, levels = behaviors)
events$Risky = events$Behavior != "Normal"
samples$Minute = samples$Time_s / 60

#test-mode drives are acted on purpose: keep them only for accuracy (Stat 7)
test_ids = sessions$Session_ID[sessions$Test_Mode == 1]
labeled = samples[samples$Session_ID %in% test_ids, ]
sessions = sessions[!(sessions$Session_ID %in% test_ids), ]
events = events[!(events$Session_ID %in% test_ids), ]
samples = samples[!(samples$Session_ID %in% test_ids), ]
cat("Real drives:", nrow(sessions), " Test drives:", length(test_ids), "\n")
