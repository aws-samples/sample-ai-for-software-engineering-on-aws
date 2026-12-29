import * as Haptics from 'expo-haptics';

// Haptics are a nice-to-have: an unsupported device (iPhone Safari, a simulator)
// must never break the game, so every call swallows its error.
const safe = (p: Promise<void>) => p.catch(() => {});

export const haptics = {
  tick: () => safe(Haptics.selectionAsync()),
  charge: (power: number) =>
    safe(
      Haptics.impactAsync(
        power > 0.8 ? Haptics.ImpactFeedbackStyle.Heavy : power > 0.5 ? Haptics.ImpactFeedbackStyle.Medium : Haptics.ImpactFeedbackStyle.Light,
      ),
    ),
  release: () => safe(Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Rigid)),
  hit: () => safe(Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success)),
  hurt: () => safe(Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error)),
  miss: () => safe(Haptics.notificationAsync(Haptics.NotificationFeedbackType.Warning)),
};
