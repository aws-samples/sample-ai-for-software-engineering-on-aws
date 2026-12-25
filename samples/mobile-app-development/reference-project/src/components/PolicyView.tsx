import type { ReactNode } from 'react';
import { ScrollView, StyleSheet, Text, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import type { PolicyDoc } from '../shared/policy';
import { Backdrop, Card, colors, TopBar } from './ui';

/** A policy page: back bar, the document text, and any extra content (buttons) under it. It scrolls, so it also fits a ~410 dp tall landscape phone. */
export function PolicyView({ doc, children }: { doc: PolicyDoc; children?: ReactNode }) {
  const insets = useSafeAreaInsets();
  return (
    <Backdrop>
      <ScrollView
        contentContainerStyle={[
          styles.page,
          { paddingTop: insets.top + 12, paddingBottom: insets.bottom + 32, paddingLeft: insets.left + 12, paddingRight: insets.right + 12 },
        ]}
      >
        <TopBar title={doc.title} />
        <Card style={styles.card}>
          {doc.notice && <Text style={styles.notice}>{doc.notice}</Text>}
          {doc.intro?.map((p, i) => (
            <Text key={i} style={styles.body}>
              {p}
            </Text>
          ))}
          {doc.sections.map((sec) => (
            <View key={sec.heading} style={styles.section}>
              <Text style={styles.h2}>{sec.heading}</Text>
              {sec.paragraphs?.map((p, i) => (
                <Text key={i} style={styles.body}>
                  {p}
                </Text>
              ))}
              {sec.items?.map((item, i) => (
                <Text key={i} style={styles.body}>
                  {/^\d+\./.test(item) ? item : `• ${item}`}
                </Text>
              ))}
            </View>
          ))}
        </Card>
        {children}
      </ScrollView>
    </Backdrop>
  );
}

const styles = StyleSheet.create({
  page: { alignItems: 'center', gap: 12 },
  card: { alignItems: 'stretch', gap: 8 },
  notice: { fontSize: 14, fontWeight: '800', color: '#d9480f', backgroundColor: '#fff4e6', borderRadius: 10, padding: 10 },
  section: { gap: 6, marginTop: 6 },
  h2: { fontSize: 17, fontWeight: '800', color: colors.ink },
  body: { fontSize: 14, color: colors.ink, lineHeight: 21 },
});
