#STAT 5: DISTRIBUTION OF CONFIDENCE SCORES FOR EACH BEHAVIOR
#run Load_data.R first

conf = events[!is.na(events$Confidence), ]
conf$Behavior = droplevels(conf$Behavior) #drop behaviors with no events

summary(conf$Confidence)

result = data.frame(
  Behavior = levels(conf$Behavior),
  Events = as.vector(table(conf$Behavior)),
  Mean = round(tapply(conf$Confidence, conf$Behavior, mean), 3),
  Median = round(tapply(conf$Confidence, conf$Behavior, median), 3),
  SD = round(tapply(conf$Confidence, conf$Behavior, sd), 3),
  Min = tapply(conf$Confidence, conf$Behavior, min),
  Q1 = round(tapply(conf$Confidence, conf$Behavior, quantile, 0.25), 3), #25% of scores are below this
  Q3 = round(tapply(conf$Confidence, conf$Behavior, quantile, 0.75), 3), #75% of scores are below this
  Max = tapply(conf$Confidence, conf$Behavior, max)
)
result

colors = c("Normal" = "grey60", "Drowsy" = "red", "Using Phone" = "orange",
           "Distracted" = "purple", "Drinking" = "blue", "Eating" = "darkgreen")

boxplot(Confidence ~ Behavior, data = conf, col = colors[levels(conf$Behavior)],
        main = "Confidence scores per behavior", ylab = "Confidence (0-1)")

if (any(conf$Behavior != "Normal")) hist(conf$Confidence[conf$Behavior != "Normal"], col = "tomato",
     main = "Confidence of risky detections", xlab = "Confidence")

if (interactive()) View(result)
write.csv(result, "output/stat5_confidence.csv", row.names = FALSE)
