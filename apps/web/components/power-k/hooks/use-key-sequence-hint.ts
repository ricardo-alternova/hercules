/**
 * Copyright (c) 2026 the Hercules contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 */

import { useTranslation } from "@plane/i18n";
// hooks
import { usePowerK } from "@/hooks/store/use-power-k";

/** The key sequence Power K binds to a command, as tooltip text ("G then C"); undefined when it has none. */
export const useKeySequenceHint = (commandId: string): string | undefined => {
  const { t } = useTranslation();
  const { commandRegistry } = usePowerK();
  const sequence = commandRegistry.getCommand(commandId)?.keySequence;
  if (!sequence) return undefined;
  // Reuse the existing Power K separator key.
  const separator = t("power_k.shortcuts_modal.sequence_separator"); // nosemgrep: typescript.react.portability.i18next.i18next-key-format
  return sequence.toUpperCase().split("").join(` ${separator} `);
};
