#STAT 1: FREQUENCY AND PERCENTAGE OF EACH BEHAVIOR
#run Load_data.R first (so events and samples exist)


#PART A: by number of EVENTS (from events.csv)
freq = table(events$Behavior) #how many events of each behavior
freq

percent = round(prop.table(freq) * 100, 1) #percentage of all events
percent


pie(freq[freq > 0], main = "Share of events") #pie without the 0 ones

#PART B: by TIME spent (from samples.csv, each row = 1 second)
seconds = table(samples$Behavior) #seconds spent in each behavior
seconds

time_percent = round(prop.table(seconds) * 100, 1) #percentage of driving time
time_percent

barplot(time_percent, main = "% of driving time in each behavior", ylab = "% of time", col = "tomato")


#PUT IT ALL IN ONE TABLE
result = data.frame(
  Behavior = names(freq),
  Events = as.vector(freq),
  Events_Percent = as.vector(percent),
  Seconds = as.vector(seconds),
  Time_Percent = as.vector(time_percent)
)
if (interactive()) View(result)

write.csv(result, "output/stat1_frequency.csv", row.names = FALSE)


#PART C: PHONE, EATING AND DRINKING EVENTS PER SESSION
unsafe = events[events$Behavior %in% c("Using Phone", "Eating", "Drinking"), ]
unsafe_count = table(factor(unsafe$Session_ID, levels = sessions$Session_ID),
                     factor(unsafe$Behavior, levels = c("Using Phone", "Eating", "Drinking")))
unsafe_count
colSums(unsafe_count) #totals for all sessions

barplot(t(unsafe_count), beside = TRUE, col = c("orange", "darkgreen", "blue"),
        main = "Phone, eating and drinking events per session", ylab = "Events",
        legend.text = colnames(unsafe_count))

unsafe_result = cbind(Session = rownames(unsafe_count), as.data.frame.matrix(unsafe_count))
if (interactive()) View(unsafe_result)
write.csv(unsafe_result, "output/stat1_unsafe_activities.csv", row.names = FALSE)
