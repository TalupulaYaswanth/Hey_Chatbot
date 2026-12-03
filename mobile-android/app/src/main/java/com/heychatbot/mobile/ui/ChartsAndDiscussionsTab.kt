package com.heychatbot.mobile.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.heychatbot.mobile.storage.DiscussionRecord
import com.heychatbot.mobile.storage.DiscussionsStore

@Composable
fun ChartsAndDiscussionsTab(
    userId: String,
    store: DiscussionsStore,
    primaryAccent: Color,
    syncedMeetingsCount: Int,
) {
    var refreshCounter by remember { mutableStateOf(0) }
    val records = remember(userId, refreshCounter) { store.listDiscussions(userId) }
    val analytics = remember(userId, refreshCounter) { store.getAnalytics(userId) }

    var chartStyle by remember { mutableStateOf("both") } // both, bar, donut
    var newTitle by remember { mutableStateOf("") }
    var newNotes by remember { mutableStateOf("") }
    var selectedCategory by remember { mutableStateOf("CODING_MENTOR") }

    LazyColumn(
        contentPadding = PaddingValues(bottom = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Text(
                "Discussions & Charts",
                style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold,
            )
            Text(
                "Local storage: ${analytics.storageDir}",
                style = MaterialTheme.typography.labelSmall,
                color = Color(0xFF94A3B8),
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }

        // Summary KPI Cards
        item {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                KpiCard("Discussions", analytics.totalDiscussions.toString(), primaryAccent, Modifier.weight(1f))
                KpiCard("Messages", analytics.totalMessages.toString(), Color(0xFF38BDF8), Modifier.weight(1f))
                KpiCard("Meetings", syncedMeetingsCount.toString(), Color(0xFFA855F7), Modifier.weight(1f))
            }
        }

        // Chart Style Switcher (scrollable on narrow screens)
        item {
            LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val options = listOf("both" to "Both Charts", "bar" to "7-Day Bar", "donut" to "Donut")
                items(options) { (key, label) ->
                    FilterChip(
                        selected = chartStyle == key,
                        onClick = { chartStyle = key },
                        label = { Text(label, maxLines = 1) },
                    )
                }
            }
        }

        if (chartStyle == "both" || chartStyle == "bar") {
            item {
                SevenDayBarChartCard(
                    last7Days = analytics.last7Days,
                    accent = primaryAccent,
                )
            }
        }

        if (chartStyle == "both" || chartStyle == "donut") {
            item {
                CategoryDonutChartCard(
                    byCategory = analytics.byCategory,
                    accent = primaryAccent,
                )
            }
        }

        // Create Local Discussion Card
        item {
            Card(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(16.dp),
                colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
                border = BorderStroke(1.dp, Color(0xFF263449)),
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Save New Local Discussion", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    OutlinedTextField(
                        value = newTitle,
                        onValueChange = { newTitle = it },
                        label = { Text("Discussion Title") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        items(DiscussionsStore.CATEGORIES) { cat ->
                            FilterChip(
                                selected = selectedCategory == cat,
                                onClick = { selectedCategory = cat },
                                label = { Text(cat) },
                            )
                        }
                    }
                    OutlinedTextField(
                        value = newNotes,
                        onValueChange = { newNotes = it },
                        label = { Text("Notes / Discussion Summary") },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Button(
                        onClick = {
                            if (newTitle.isNotBlank()) {
                                store.createDiscussion(
                                    userId = userId,
                                    title = newTitle,
                                    category = selectedCategory,
                                    initialMessage = newNotes,
                                )
                                newTitle = ""
                                newNotes = ""
                                refreshCounter++
                            }
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = primaryAccent),
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("Save Discussion to Local Files", fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        item {
            Text("Saved Local Discussions (${records.size})", style = MaterialTheme.typography.titleMedium)
        }

        items(records) { rec ->
            DiscussionItemCard(
                record = rec,
                accent = primaryAccent,
                onDelete = {
                    store.deleteDiscussion(rec.discussionId)
                    refreshCounter++
                },
            )
        }
    }
}

@Composable
private fun KpiCard(label: String, value: String, color: Color, modifier: Modifier = Modifier) {
    Card(
        modifier = modifier,
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF162033)),
        border = BorderStroke(1.dp, Color(0xFF263449)),
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Text(value, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, color = color)
            Text(label, style = MaterialTheme.typography.labelSmall, color = Color(0xFF94A3B8))
        }
    }
}

@Composable
private fun SevenDayBarChartCard(last7Days: Map<String, Int>, accent: Color) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
        border = BorderStroke(1.dp, Color(0xFF263449)),
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Text("7-Day Local Activity", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
            Spacer(modifier = Modifier.height(10.dp))
            val entries = last7Days.entries.toList()
            val maxVal = (entries.maxOfOrNull { it.value } ?: 1).coerceAtLeast(1)

            Canvas(modifier = Modifier.fillMaxWidth().height(120.dp)) {
                val count = entries.size.coerceAtLeast(1)
                val slotW = size.width / count
                val barW = slotW * 0.44f
                entries.forEachIndexed { idx, (_, value) ->
                    val ratio = value.toFloat() / maxVal.toFloat()
                    val barH = (size.height - 16f) * ratio
                    val x = idx * slotW + (slotW - barW) / 2f
                    val y = size.height - barH
                    drawRoundRect(
                        color = if (value > 0) accent else Color(0xFF1E293B),
                        topLeft = Offset(x, y),
                        size = Size(barW, barH.coerceAtLeast(6f)),
                        cornerRadius = CornerRadius(10f, 10f),
                    )
                }
            }
            Spacer(modifier = Modifier.height(6.dp))
            Row(modifier = Modifier.fillMaxWidth()) {
                entries.forEach { (dateStr, valCount) ->
                    Column(
                        modifier = Modifier.weight(1f),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text(
                            text = dateStr.takeLast(5),
                            fontSize = 10.sp,
                            maxLines = 1,
                            textAlign = TextAlign.Center,
                            color = Color(0xFF94A3B8),
                        )
                        Text(
                            text = "$valCount",
                            fontSize = 10.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            color = if (valCount > 0) accent else Color(0xFF64748B),
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun CategoryDonutChartCard(byCategory: Map<String, Int>, accent: Color) {
    val palette = listOf(
        accent,
        Color(0xFF38BDF8),
        Color(0xFFA855F7),
        Color(0xFFF59E0B),
        Color(0xFFF43F5E),
    )
    val total = byCategory.values.sum()

    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
        border = BorderStroke(1.dp, Color(0xFF263449)),
    ) {
        Column(modifier = Modifier.padding(14.dp)) {
            Text("Discussions by Category", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
            Spacer(modifier = Modifier.height(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(modifier = Modifier.size(110.dp), contentAlignment = Alignment.Center) {
                    Canvas(modifier = Modifier.size(96.dp)) {
                        if (total == 0) {
                            drawArc(
                                color = Color(0xFF1E293B),
                                startAngle = 0f,
                                sweepAngle = 360f,
                                useCenter = false,
                                style = Stroke(width = 22f),
                            )
                        } else {
                            var start = -90f
                            byCategory.values.forEachIndexed { idx, count ->
                                if (count > 0) {
                                    val sweep = (count.toFloat() / total.toFloat()) * 360f
                                    drawArc(
                                        color = palette[idx % palette.size],
                                        startAngle = start,
                                        sweepAngle = sweep,
                                        useCenter = false,
                                        style = Stroke(width = 22f, cap = StrokeCap.Butt),
                                    )
                                    start += sweep
                                }
                            }
                        }
                    }
                    Text("$total", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleMedium)
                }
                Spacer(modifier = Modifier.width(14.dp))
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    byCategory.entries.forEachIndexed { idx, (cat, count) ->
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(
                                modifier = Modifier
                                    .size(10.dp)
                                    .clip(CircleShape)
                                    .background(palette[idx % palette.size])
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text("$cat: $count", style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun DiscussionItemCard(
    record: DiscussionRecord,
    accent: Color,
    onDelete: () -> Unit,
) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(14.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFF0F172A)),
        border = BorderStroke(1.dp, Color(0xFF263449)),
    ) {
        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(record.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                Text(record.category, color = accent, style = MaterialTheme.typography.labelSmall)
            }
            Text(
                "Messages: ${record.messages.size} • File: ${record.filePath.substringAfterLast('/')}",
                style = MaterialTheme.typography.labelSmall,
                color = Color(0xFF94A3B8),
            )
            record.messages.lastOrNull()?.let { last ->
                Text(last.text.take(120), style = MaterialTheme.typography.bodySmall)
            }
            OutlinedButton(onClick = onDelete, shape = RoundedCornerShape(8.dp)) {
                Text("Delete Local File")
            }
        }
    }
}
