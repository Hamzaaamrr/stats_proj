#STAT 2: % OF DRIVING TIME IN EACH BEHAVIOR, PER SESSION
#run Load_data.R first (so samples exists)
#samples.csv: each row = 1 second, so counting rows = counting seconds


#seconds in each behavior for each session (rows = sessions, columns = behaviors)
seconds = table(samples$Session_ID, samples$Behavior)
seconds

#turn into % of each session (margin = 1 means each ROW adds up to 100%)
time_percent = round(prop.table(seconds, margin = 1) * 100, 1)
time_percent

#risky % of each session (everything except Normal)
risky_percent = 100 - time_percent[, "Normal"]
risky_percent

#which session was the riskiest
which.max(risky_percent)


#CHARTS
colors = c("grey60", "red", "orange", "purple", "blue", "darkgreen") #same order as behaviors

#stacked bar: each bar is one session, split by behavior
barplot(t(time_percent), #t() flips the table so each session becomes one bar
        main = "% of time in each behavior per session",
        ylab = "% of session time", col = colors,
        legend.text = colnames(time_percent),
        args.legend = list(x = "topright", cex = 0.7))

barplot(risky_percent, main = "% of risky time per session",
        ylab = "% of session time", col = "tomato")


#PUT IT IN ONE TABLE
result = as.data.frame.matrix(time_percent) #table -> data frame
result = cbind(Session = rownames(result), result, Risky = risky_percent)
if (interactive()) View(result)

write.csv(result, "output/stat2_time_per_session.csv", row.names = FALSE)
