/** An email address that breaks after its @ first, so a narrow row reads. */
export function Address({ of }: { of: string }) {
  const [name, host] = of.split("@");
  return (
    <span className="[overflow-wrap:anywhere]">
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
