# Missão 4 — Connect Studio (App Nativo iOS via Capacitor)

Este diretório já está configurado para empacotar o **Assessor Studio** como aplicativo nativo de iPhone (eliminando a barrinha do Safari no teclado e habilitando notificações push nativas).

## Como compilar no seu Mac (com Xcode instalado)
```bash
cd Assessor-Studio/mobile-ios
npm init -y
npm install @capacitor/core @capacitor/cli @capacitor/ios
npx cap add ios
npx cap open ios
```
No Xcode: selecione seu iPhone conectado (ou TestFlight) e clique em **Run (▶)**.
