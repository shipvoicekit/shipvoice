/** An email address that breaks after its @ first, so a narrow row reads. */
export function Address({ of }: { of: string }) {
  const [name, host] = of.split("@");
  return (
    <span className="max-sm:[overflow-wrap:anywhere] sm:break-words">
      {name}
      {host !== undefined && (
        <>
          @<wbr />
          {host}
        </>
      )}
    </span>
  );
}
