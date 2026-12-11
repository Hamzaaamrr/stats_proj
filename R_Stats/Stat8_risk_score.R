#STAT 8: RISK SCORE (0-100) PER SESSION AND PER DRIVER
#run Load_data.R first
#0 = normal the whole time, 100 = drowsy or on the phone the whole time

weights = c("Normal" = 0, "Drowsy" = 3, "Using Phone" = 3,
            "Distracted" = 2, "Drinking" = 1, "Eating" = 1)
samples$Weight = weights[as.character(samples$Behavior)]

#leave out sessions shorter than 60 seconds (too short to judge)
length_s = table(samples$Session_ID)
long = names(length_s[length_s >= 60])
s = samples[samples$Session_ID %in% long, ]

if (length(long) == 0) {
  cat("No session is 60 seconds or longer yet, so there is no risk score.\n")
} else {
  score_of = function(w) round(sum(w) / (3 * length(w)) * 100, 1)

  session_score = tapply(s$Weight, s$Session_ID, score_of)
  driver_score = tapply(s$Weight, s$Driver_ID, score_of)

  band = function(score) {
    cut(score, breaks = c(0, 10, 25, 100), labels = c("Low", "Medium", "High"),
        right = FALSE, include.lowest = TRUE)
  }

  sessions_result = data.frame(Session = names(session_score),
                               Driver = tapply(s$Driver_ID, s$Session_ID, function(x) x[1]),
                               Risk_Score = as.vector(session_score),
                               Band = band(session_score))
  print(sessions_result)

  drivers_result = data.frame(Driver = names(driver_score),
                              Risk_Score = as.vector(driver_score),
                              Band = band(driver_score))
  drivers_result = drivers_result[order(drivers_result$Risk_Score, decreasing = TRUE), ]
  print(drivers_result)

  #which behaviors make up each driver's score
  points = tapply(s$Weight, list(s$Driver_ID, s$Behavior), sum)
  points[is.na(points)] = 0
  points = round(points / (3 * as.vector(table(s$Driver_ID))) * 100, 1)
  print(points)

  band_colors = c("Low" = "seagreen", "Medium" = "orange", "High" = "firebrick")
  barplot(sessions_result$Risk_Score, names.arg = sessions_result$Session, ylim = c(0, 100),
          col = band_colors[as.character(sessions_result$Band)],
          main = "Risk score per session", ylab = "Risk score (0-100)")
  barplot(drivers_result$Risk_Score, names.arg = drivers_result$Driver, ylim = c(0, 100),
          col = band_colors[as.character(drivers_result$Band)],
          main = "Driver ranking", ylab = "Risk score (0-100)")

  if (interactive()) View(sessions_result)
  write.csv(sessions_result, "output/stat8_session_scores.csv", row.names = FALSE)
  write.csv(drivers_result, "output/stat8_driver_scores.csv", row.names = FALSE)
}
