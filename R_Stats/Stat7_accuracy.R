#STAT 7: ACCURACY, PRECISION, RECALL, CONFUSION MATRIX
#run Load_data.R first
#needs test-mode sessions: True_Label = what the driver was REALLY doing

test = labeled[!is.na(labeled$True_Label) & labeled$True_Label != "", ] #labeled = test-mode drives (Load_data.R)

if (nrow(test) == 0) {
  cat("No labeled test-mode data yet. Record sessions in test mode first.\n")
  unlink(c("output/stat7_confusion_matrix.csv", "output/stat7_accuracy.csv")) #remove old results
} else {
  test$True_Label = factor(test$True_Label, levels = behaviors)

  #rows = what really happened, columns = what the app said
  confusion = table(Real = test$True_Label, App = test$Behavior)
  print(confusion)

  accuracy = round(sum(diag(confusion)) / sum(confusion) * 100, 1)
  cat("Accuracy:", accuracy, "%\n")

  #precision: when the app says it, how often is it right
  #recall: of the real behavior, how much did the app catch
  precision = round(diag(confusion) / colSums(confusion) * 100, 1)
  recall = round(diag(confusion) / rowSums(confusion) * 100, 1)
  f1 = round(2 * precision * recall / (precision + recall), 1)

  result = data.frame(Behavior = behaviors,
                      Real_Seconds = as.vector(rowSums(confusion)),
                      Precision = as.vector(precision),
                      Recall = as.vector(recall),
                      F1 = as.vector(f1))
  print(result)

  #accuracy of each test session
  per_session = round(tapply(test$Behavior == test$True_Label, test$Session_ID, mean) * 100, 1)
  print(per_session)

  barplot(t(as.matrix(result[, c("Precision", "Recall")])), beside = TRUE,
          names.arg = result$Behavior, col = c("steelblue", "orange"), ylim = c(0, 100),
          main = "Precision and recall per behavior", ylab = "%",
          legend.text = c("Precision", "Recall"))

  #confusion matrix as a picture (darker = more seconds)
  row_percent = prop.table(confusion, margin = 1) * 100
  row_percent[is.nan(row_percent)] = NA #behaviors never acted out
  par(mar = c(5, 8, 4, 2)) #more room for the labels on the left
  image(1:6, 1:6, t(row_percent[6:1, ]), col = hcl.colors(20, "Blues", rev = TRUE),
        axes = FALSE, main = "Confusion matrix (row %)", xlab = "App said", ylab = "")
  axis(1, at = 1:6, labels = behaviors, cex.axis = 0.7)
  axis(2, at = 1:6, labels = rev(behaviors), cex.axis = 0.7, las = 1)
  labels = round(t(row_percent[6:1, ])) #same layout as the picture
  labels[is.na(labels)] = "-"
  text(rep(1:6, 6), rep(1:6, each = 6), labels, cex = 0.8)
  par(mar = c(5, 4, 4, 2)) #back to normal

  if (interactive()) View(result)
  matrix_table = cbind(Real = behaviors, as.data.frame.matrix(confusion))
  write.csv(matrix_table, "output/stat7_confusion_matrix.csv", row.names = FALSE)
  write.csv(result, "output/stat7_accuracy.csv", row.names = FALSE)
}
