#STAT 4: WHEN IN A TRIP DO RISKY BEHAVIORS HAPPEN?
#run Load_data.R first

samples$Minute_Bin = floor(samples$Minute) #0 = first minute, 1 = second minute ...
samples$Risky = samples$Behavior != "Normal"

seconds = table(samples$Minute_Bin) #how much data in each minute
risky_percent = round(tapply(samples$Risky, samples$Minute_Bin, mean) * 100, 1)
risky_percent

#which behaviors happen in which minute
by_minute = table(samples$Minute_Bin, samples$Behavior)
by_minute

barplot(risky_percent, col = "tomato", names.arg = names(risky_percent),
        main = "% of risky time in each minute of the trip",
        xlab = "Minute of the trip (0 = first)", ylab = "% risky")

colors = c("grey60", "red", "orange", "purple", "blue", "darkgreen")
barplot(t(prop.table(by_minute, margin = 1) * 100), col = colors,
        main = "Behaviors in each minute of the trip",
        xlab = "Minute of the trip", ylab = "% of time",
        legend.text = colnames(by_minute), args.legend = list(x = "topright", cex = 0.7))

#first half vs second half of each session
half = ifelse(samples$Time_s < ave(samples$Time_s, samples$Session_ID, FUN = max) / 2,
              "First half", "Second half")
halves = round(tapply(samples$Risky, half, mean) * 100, 1)
halves
write.csv(data.frame(Half = names(halves), Risky_Percent = as.vector(halves)),
          "output/stat4_halves.csv", row.names = FALSE)

result = data.frame(Minute = names(risky_percent),
                    Seconds = as.vector(seconds),
                    Risky_Percent = as.vector(risky_percent))
if (interactive()) View(result)
write.csv(result, "output/stat4_time_patterns.csv", row.names = FALSE)
