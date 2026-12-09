package main

import (
	"bytes"
	"context"
	"fmt"
	"github.com/opencontainers/go-digest"
	v1 "github.com/opencontainers/image-spec/specs-go/v1"
	"github.com/oras-project/oras-go/v3"
	"github.com/oras-project/oras-go/v3/content"
	"github.com/oras-project/oras-go/v3/content/oci"
	"os"
	"path/filepath"
)

func must[T any](v T, err error) T {
	if err != nil {
		panic(err)
	}
	return v
}
func check(err error) {
	if err != nil {
		panic(err)
	}
}
func main() {
	if len(os.Args) != 4 {
		fmt.Fprintln(os.Stderr, "usage: local-oci-handoff input-bundle output-bundle fresh-workdir")
		os.Exit(2)
	}
	ctx := context.Background()
	body := must(os.ReadFile(os.Args[1]))
	work := os.Args[3]
	check(os.Mkdir(work, 0700))
	src := must(oci.New(filepath.Join(work, "sender")))
	dst := must(oci.New(filepath.Join(work, "receiver")))
	layer := v1.Descriptor{MediaType: "application/vnd.example.wheel-relay.bundle.v1+tar", Digest: digest.FromBytes(body), Size: int64(len(body))}
	check(src.Push(ctx, layer, bytes.NewReader(body)))
	manifest := must(oras.PackManifest(ctx, src, oras.PackManifestVersion1_1, "application/vnd.example.wheel-relay.v1", oras.PackManifestOptions{Layers: []v1.Descriptor{layer}}))
	check(src.Tag(ctx, manifest, "handoff"))
	received := must(oras.Copy(ctx, src, "handoff", dst, "handoff", oras.DefaultCopyOptions))
	if received.Digest != manifest.Digest {
		panic("manifest digest changed")
	}
	verify := must(oras.VerifyGraph(ctx, dst, received, oras.DefaultVerifyGraphOptions))
	if !verify.OK() {
		panic("OCI graph verification failed")
	}
	out := must(content.FetchAll(ctx, dst, layer))
	if !bytes.Equal(body, out) {
		panic("bundle bytes changed")
	}
	f := must(os.OpenFile(os.Args[2], os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600))
	n := must(f.Write(out))
	check(f.Close())
	if n != len(out) {
		panic("short write")
	}
	fmt.Printf("ORAS graph OK: manifest=%s bundle=%s bytes=%d\n", manifest.Digest, layer.Digest, len(out))
}
