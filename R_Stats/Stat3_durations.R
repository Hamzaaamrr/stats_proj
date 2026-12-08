#STAT 3: NUMBER AND DURATION OF DROWSY AND DISTRACTED EVENTS PER SESSION
#run Load_data.R first

dd = events[events$Behavior == "Drowsy" | events$Behavior == "Distracted", ]
dd$Behavior = droplevels(dd$Behavior) #keep only these 2 behaviors

#number of events per session
counts = table(dd$Session_ID, dd$Behavior)
counts

#duration per session (seconds)
total = tapply(dd$Duration_s, list(dd$Session_ID, dd$Behavior), sum)
average = tapply(dd$Duration_s, list(dd$Session_ID, dd$Behavior), mean)
middle = tapply(dd$Duration_s, list(dd$Session_ID, dd$Behavior), median)
longest = tapply(dd$Duration_s, list(dd$Session_ID, dd$Behavior), max)
total[is.na(total)] = 0 #NA = no events of that kind in that session
round(average, 1)
longest

#duration summary for all sessions together
summary(dd$Duration_s[dd$Behavior == "Drowsy"])
summary(dd$Duration_s[dd$Behavior == "Distracted"])

barplot(t(counts), beside = TRUE, col = c("red", "purple"),
        main = "Drowsy and distracted events per session", ylab = "Events",
        legend.text = colnames(counts))

boxplot(Duration_s ~ Behavior, data = dd, col = c("red", "purple"),
        main = "How long drowsy and distracted events last", ylab = "Seconds")

result = data.frame(
  Session = rownames(counts),
  Drowsy_Events = counts[, "Drowsy"],
  Drowsy_Total_s = round(total[, "Drowsy"], 1),
  Drowsy_Mean_s = round(average[, "Drowsy"], 1),
  Drowsy_Median_s = round(middle[, "Drowsy"], 1),
  Drowsy_Longest_s = longest[, "Drowsy"],
  Distracted_Events = counts[, "Distracted"],
  Distracted_Total_s = round(total[, "Distracted"], 1),
  Distracted_Mean_s = round(average[, "Distracted"], 1),
  Distracted_Median_s = round(middle[, "Distracted"], 1),
  Distracted_Longest_s = longest[, "Distracted"]
)
if (interactive()) View(result)
write.csv(result, "output/stat3_durations.csv", row.names = FALSE)
