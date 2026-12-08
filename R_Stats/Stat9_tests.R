#STAT 9: ARE THE DIFFERENCES REAL OR JUST CHANCE?
#run Load_data.R first
#rule: p < 0.05 means a real difference

risky = events[events$Risky, ]
risky$Behavior = droplevels(risky$Behavior)

#compare drivers if we have 2 or more, otherwise compare sessions
if (length(unique(risky$Driver_ID)) >= 2) {
  group = risky$Driver_ID
  by = "drivers"
} else {
  group = risky$Session_ID
  by = "sessions"
}

#TEST 1 (chi-square): is the mix of risky behaviors different between groups?
mix = table(group, risky$Behavior)
mix
test1 = chisq.test(mix, simulate.p.value = TRUE, B = 10000) #simulated because counts are small
test1

#TEST 2 (Kruskal-Wallis): do some risky behaviors last longer than others?
test2 = kruskal.test(Duration_s ~ Behavior, data = risky)
test2
tapply(risky$Duration_s, risky$Behavior, median)

answer = function(p) ifelse(p < 0.05, "YES - real difference", "NO - could be chance")

result = data.frame(
  Test = c("Chi-square", "Kruskal-Wallis"),
  Question = c(paste0("Different mix of risky behaviors between ", by, "?"),
               "Do some risky behaviors last longer?"),
  p_value = round(c(test1$p.value, test2$p.value), 4),
  Answer = answer(c(test1$p.value, test2$p.value))
)
if (interactive()) View(result)
write.csv(result, "output/stat9_tests.csv", row.names = FALSE)
