import { contextBridge } from "electron";

export interface DocForgeDesktopBridge {
  readonly isDesktop: true;
  readonly platform: NodeJS.Platform;
  readonly electronVersion: string;
}

const bridge: DocForgeDesktopBridge = {
  isDesktop: true,
  platform: process.platform,
  electronVersion: process.versions.electron,
};

contextBridge.exposeInMainWorld("docforgeDesktop", bridge);
