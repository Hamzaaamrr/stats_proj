#STAT 6: COMPARE SESSIONS BY HOW OFTEN RISKY BEHAVIORS HAPPEN
#run Load_data.R first
#sessions have different lengths, so we compare events PER MINUTE

risky = events[events$Risky, ]
risky_count = table(factor(risky$Session_ID, levels = sessions$Session_ID))

result = data.frame(
  Session = sessions$Session_ID,
  Driver = sessions$Driver_ID,
  Minutes = round(sessions$Duration_s / 60, 1),
  Risky_Events = as.vector(risky_count)
)
result$Per_Minute = round(result$Risky_Events / result$Minutes, 2)

#each risky behavior per session
by_behavior = table(factor(risky$Session_ID, levels = sessions$Session_ID), droplevels(risky$Behavior))
result = cbind(result, as.data.frame.matrix(by_behavior))

result = result[order(result$Per_Minute, decreasing = TRUE), ] #riskiest first
result

barplot(result$Per_Minute, names.arg = result$Session, col = "tomato",
        main = "Risky events per minute (riskiest first)", ylab = "Events per minute")

if (ncol(by_behavior) > 0) barplot(t(by_behavior), col = c("red", "orange", "purple", "blue", "darkgreen")[1:ncol(by_behavior)],
        main = "Risky events per session by type", ylab = "Events",
        legend.text = colnames(by_behavior), args.legend = list(x = "topright", cex = 0.7))

if (interactive()) View(result)
write.csv(result, "output/stat6_session_comparison.csv", row.names = FALSE)
