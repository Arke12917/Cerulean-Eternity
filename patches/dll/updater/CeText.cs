// The texts the player sees, one set per target: Chinese for the CN build, English for every other. The build defines TARGET_CN for the CN game.
namespace Game
{
    public static partial class CeUpdate
    {
#if TARGET_CN
        // The dialog title.
        private const string TxtTitle = "Cerulean Eternity";
        // The start of the update question; the new release's stamp follows it.
        private const string TxtAvailable = "发现新版本：";
        // The size of the download goes between these two, in megabytes.
        private const string TxtSizeOpen = "（";
        private const string TxtSizeClose = " MB）。";
        // The buttons: start the download, leave the game, try the failed update again.
        private const string TxtDownload = "下载";
        private const string TxtQuit = "退出";
        private const string TxtRetry = "重试";
        // The loading text while downloading: the done and total kilobytes go after it and between the two parts.
        private const string TxtProgress = "正在下载更新：";
        // The message once the files are replaced: the game has to be opened again.
        private const string TxtInstalled = "更新已安装，请重新打开游戏。";
        // The start of the failure message; the reason follows it.
        private const string TxtFailed = "更新失败：";
#else
        // The dialog title.
        private const string TxtTitle = "Cerulean Eternity";
        // The start of the update question; the new release's stamp follows it.
        private const string TxtAvailable = "Update available: ";
        // The size of the download goes between these two, in megabytes.
        private const string TxtSizeOpen = " (";
        private const string TxtSizeClose = " MB).";
        // The buttons: start the download, leave the game, try the failed update again.
        private const string TxtDownload = "Download";
        private const string TxtQuit = "Quit";
        private const string TxtRetry = "Retry";
        // The loading text while downloading: the done and total kilobytes go after it and between the two parts.
        private const string TxtProgress = "Downloading update: ";
        // The message once the files are replaced: the game has to be opened again.
        private const string TxtInstalled = "Update installed. Please reopen the game.";
        // The start of the failure message; the reason follows it.
        private const string TxtFailed = "The update failed: ";
#endif
    }
}
