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

#each test needs at least 2 of the things it compares
enough_groups = length(unique(group)) >= 2
enough_behaviors = length(unique(risky$Behavior)) >= 2

#TEST 1 (chi-square): is the mix of risky behaviors different between groups?
if (enough_groups & enough_behaviors) {
  mix = table(group, risky$Behavior)
  print(mix)
  test1 = chisq.test(mix, simulate.p.value = TRUE, B = 10000) #simulated because counts are small
  print(test1)
  p1 = test1$p.value
} else {
  cat("Chi-square needs 2+", by, "and 2+ kinds of risky behavior.\n")
  p1 = NA
}

#TEST 2 (Kruskal-Wallis): do some risky behaviors last longer than others?
if (enough_behaviors) {
  test2 = kruskal.test(Duration_s ~ Behavior, data = risky)
  print(test2)
  print(tapply(risky$Duration_s, risky$Behavior, median))
  p2 = test2$p.value
} else {
  cat("Kruskal-Wallis needs 2+ kinds of risky behavior.\n")
  p2 = NA
}

answer = function(p) ifelse(is.na(p), "Not enough data yet",
                     ifelse(p < 0.05, "YES - real difference", "NO - could be chance"))

result = data.frame(
  Test = c("Chi-square", "Kruskal-Wallis"),
  Question = c(paste0("Different mix of risky behaviors between ", by, "?"),
               "Do some risky behaviors last longer?"),
  p_value = round(c(p1, p2), 4),
  Answer = answer(c(p1, p2))
)
if (interactive()) View(result)
write.csv(result, "output/stat9_tests.csv", row.names = FALSE)
