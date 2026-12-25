// The two values a release sets: where the signed index is published and which public keys it may be signed with.
// They were written here by hand when the signing key was generated (installer/updcli.py keygen prints the public key), and the same key goes into installer/updrun.py
// (the PC runner): tests/test_updater_engine.py fails when the two files disagree. dll_chain.py refuses to build the updater into a DLL while no key is set.
namespace Game
{
    public static partial class CeUpdate
    {
        // Where the signed index and its signature are published: the assets of this project's release named "updates" (the index file name is index_<target>.txt).
        private const string IndexBase = "https://github.com/Arke12917/Cerulean-Eternity/releases/download/updates/";
        // The two accepted public keys as 64 hex digits. Two slots so a key can be replaced without a second update: the old key signs the update that adds the new one.
        // The second is empty while no replacement is planned. The first is the release key (generated 2026-12-25; its private half is kept outside every repository).
        private const string PublicKeyA = "dc3e8b38189733944d6540375ab9a742a273e2563fb93849b497e14ccd4398a8";
        private const string PublicKeyB = "";
    }
}
